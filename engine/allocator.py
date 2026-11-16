"""Storefront Part 2: the grant allocator.

Splits a business's grant money across its five cost buckets. The starting
target is the StatCan industry average; once enough users have come through,
it becomes a target learned from the businesses in that segment that are
doing well.

Pure computation: no files, network, or notebook calls, so this module runs
unchanged in Colab, under pytest, or behind a web server. Ported from the original
notebook (storefront.py); the web adapter lives in engine/allocation_api.py.

Typical use:

    result = recommend(intake, grants)
    if isinstance(result, NeedsConfirmation):   # show result.flags; once the owner confirms them:
        result = recommend(intake, grants, deliberate={f.category for f in result.flags})
"""

from __future__ import annotations

from collections import Counter
from dataclasses import dataclass, field
from typing import Literal, Mapping, Sequence

import numpy as np
from scipy.special import betainc, betaincinv

CATEGORIES = ("payroll", "compliance", "overhead", "direct", "discretionary")
PAYROLL, COMPLIANCE, OVERHEAD, DIRECT, DISCRETIONARY = range(len(CATEGORIES))
K = len(CATEGORIES)

# How each bucket is named to the owner.
CATEGORY_LABELS = {
    "payroll": "Payroll",
    "compliance": "Compliance",
    "overhead": "Overhead",
    "direct": "Direct materials",
    "discretionary": "Discretionary",
}

# Percent of spending by bucket: StatCan industry averages (the Storefront cost table).
PRIOR_SHARES = {
    "professional": (48, 9, 27, 15, 1),
    "personal_svc": (48, 5, 28, 18, 1),
    "tourism":      (34, 12, 42, 11, 1),
    "retail":       (17, 3, 17, 63, 0),
    "food_service": (34, 4, 26, 36, 0),
    "other":        (38, 6, 25, 30, 1),
}

# Stage 1 sectors that have no column in the cost table yet. They use "other"
# until one is added to PRIOR_SHARES.
FALLBACK_SECTORS = frozenset({"manufacturing", "tech", "life_sciences", "agri_food", "arts", "trades"})

# How reasons refer to a sector's typical business.
SECTOR_NOUN = {
    "professional": "professional services firms",
    "personal_svc": "personal service businesses",
    "tourism": "tourism businesses",
    "retail": "shops",
    "food_service": "restaurants and food services",
    "other": "businesses in other sectors",
}

# ---------------------------------------------------------------------------
# Settings. Each is a judgment call; the comment says what it controls.
# ---------------------------------------------------------------------------
FLOOR = 0.005               # added to every published share, so a published 0% reads as rare, not impossible
ESTIMATE_OWN_WEIGHT = 0.25  # an estimated split counts for a quarter; the industry average supplies the rest
SPREAD = 12.0               # how much real businesses vary around the average; kept wide on purpose
FLAG_BELOW = 1e-2           # rarer than 1 in 100: ask the owner to confirm
REJECT_BELOW = 1e-6         # rarer than 1 in a million...
REJECT_MIN_BUCKETS = 2      # ...in at least this many buckets at once: reject
COMPLIANCE_ASK_BELOW = 0.01 # compliance under 1% of spending always asks: the wide spread alone can't catch it
FUNDED_MIN_SHARE = 0.01     # a bucket counts as funded if it gets at least 1% of the grant money

BOOKS_PRECISION = 200.0     # how far figures from books may be off (about 3 points on a 25% share)
ESTIMATE_PRECISION = 40.0   # how far estimates may be off (about 7 points on a 25% share)
FIRMNESS_DRAWS = 2000
FIRMNESS_SEED = 20261114    # fixed, so the same answers always get the same labels
FIRM_AT, LIKELY_AT = 0.90, 0.60

MIN_DOING_WELL = 30         # a segment's target holds still until this many of its businesses are doing well
PRIOR_WEIGHT = 100.0        # the StatCan average counts as this many businesses of evidence
UNCONFIRMED_CAP = 0.5       # until check-ins agree, the target moves at most halfway toward the data
FOLLOWED_WEIGHT = 2.0       # a check-in from a business that followed the advice counts double
SIZE_BANDS = ((1, 4, "1-4"), (5, 19, "5-19"), (20, None, "20+"))
THOMPSON_TRIES = 20

RevenueTrend = Literal["up", "flat", "down"]
ProfitStatus = Literal["making", "breaking_even", "losing"]
_TRENDS = ("up", "flat", "down")
_PROFITS = ("making", "breaking_even", "losing")


# ---------------------------------------------------------------------------
# Inputs
# ---------------------------------------------------------------------------
@dataclass(frozen=True)
class Grant:
    """One grant from Part 1. `allowed` is the set of buckets it may pay for; None means any."""

    name: str
    amount: float
    allowed: frozenset[str] | None = None

    def __post_init__(self):
        if not self.name:
            raise ValueError("grant needs a name")
        if not np.isfinite(self.amount) or self.amount <= 0:
            raise ValueError(f"{self.name}: amount must be a positive number")
        if self.allowed is not None:
            allowed = frozenset(self.allowed)
            if not allowed:
                raise ValueError(f"{self.name}: allowed is empty; use None for an unrestricted grant")
            _check_categories(allowed, self.name)
            object.__setattr__(self, "allowed", allowed)


@dataclass(frozen=True)
class Intake:
    """What the owner told us. Every field after `employees` may be skipped."""

    sector: str
    employees: int
    spending: Mapping[str, float] | None = None  # last year's dollars per bucket
    from_books: bool = False
    revenue_trend: RevenueTrend | None = None    # versus the same months last year
    profit_status: ProfitStatus | None = None

    def __post_init__(self):
        _check_sector(self.sector)
        _check_employees(self.employees)
        if self.spending is not None:
            if set(self.spending) != set(CATEGORIES):
                raise ValueError(f"spending needs exactly these keys: {', '.join(CATEGORIES)}")
            if not all(np.isfinite(float(v)) for v in self.spending.values()):
                raise ValueError("spending amounts must be finite numbers")
        if self.revenue_trend not in (None, *_TRENDS):
            raise ValueError(f"revenue_trend must be one of {_TRENDS} or None")
        if self.profit_status not in (None, *_PROFITS):
            raise ValueError(f"profit_status must be one of {_PROFITS} or None")


def _check_sector(sector):
    if sector not in PRIOR_SHARES and sector not in FALLBACK_SECTORS:
        raise ValueError(f"unknown sector: {sector!r}")


def _check_employees(employees):
    if isinstance(employees, bool) or not isinstance(employees, (int, np.integer)) or employees < 1:
        raise ValueError("employees must be a whole number, at least 1")


def _check_categories(names, context):
    unknown = set(names) - set(CATEGORIES)
    if unknown:
        raise ValueError(f"{context}: unknown buckets {sorted(unknown)}")


# ---------------------------------------------------------------------------
# Industry averages and the gate
# ---------------------------------------------------------------------------
def prior_key(sector: str) -> str:
    """The cost-table column a sector uses."""
    _check_sector(sector)
    return sector if sector in PRIOR_SHARES else "other"


def industry_average(sector: str) -> np.ndarray:
    """The sector's average split as fractions, with FLOOR added so no bucket is exactly zero."""
    shares = np.asarray(PRIOR_SHARES[prior_key(sector)], dtype=float) / 100 + FLOOR
    return shares / shares.sum()


def _beta_params(sector):
    # One bucket's share under a Dirichlet(SPREAD * average) is Beta(a, total - a).
    a = SPREAD * industry_average(sector)
    return a, a.sum() - a


def rarity(shares: np.ndarray, sector: str) -> np.ndarray:
    """Per bucket: the chance a business in this sector reports a share at least this far from typical."""
    a, b = _beta_params(sector)
    x = np.clip(np.asarray(shares, dtype=float), FLOOR, 1 - FLOOR)
    lower = betainc(a, b, x)
    upper = betainc(b, a, 1 - x)  # 1 - CDF, computed directly so tiny tails stay accurate
    return np.minimum(1.0, 2 * np.minimum(lower, upper))


def typical_range(sector: str) -> tuple[np.ndarray, np.ndarray]:
    """Per bucket: the range that does not trigger a flag."""
    a, b = _beta_params(sector)
    return betaincinv(a, b, FLAG_BELOW / 2), betaincinv(a, b, 1 - FLAG_BELOW / 2)


@dataclass(frozen=True)
class Flag:
    category: str
    reported: float      # share of spending the owner entered
    typical_low: float
    typical_high: float
    chance: float        # chance a business in this sector reports a figure this far out
    message: str


def _flags(reported, p, sector) -> list[Flag]:
    """Statistical flags from the gate, plus the one risk rule: near-zero compliance always asks."""
    low, high = typical_range(sector)
    noun = SECTOR_NOUN[prior_key(sector)]
    flags = []
    for i, name in enumerate(CATEGORIES):
        unusual = p[i] < FLAG_BELOW
        risky = i == COMPLIANCE and reported[i] < COMPLIANCE_ASK_BELOW
        if not (unusual or risky):
            continue
        usual = (f"under {_pct(high[i])}" if low[i] < 0.01 else f"between {_pct(low[i])} and {_pct(high[i])}")
        msg = f"{CATEGORY_LABELS[name]} is {_pct(reported[i])} of the spending you entered. For {noun} it is usually {usual}"
        msg += f"; {_odds(p[i])} report a figure this far out." if unusual else "."
        if i == COMPLIANCE and (risky or reported[i] < low[i]):
            msg += (" Almost nothing spent here can mean a lapsed insurance policy, license, or permit, "
                    "which can close a business outright.")
        flags.append(Flag(name, float(reported[i]), float(low[i]), float(high[i]), float(p[i]),
                          msg + " Is this right?"))
    return flags


# ---------------------------------------------------------------------------
# Results
# ---------------------------------------------------------------------------
@dataclass(frozen=True)
class Rejected:
    reasons: tuple[str, ...]


@dataclass(frozen=True)
class NeedsConfirmation:
    """Show these to the owner. Call recommend again with the confirmed buckets in `deliberate`."""

    flags: tuple[Flag, ...]


@dataclass(frozen=True)
class Line:
    category: str
    dollars: float
    by_grant: dict[str, float]  # only the grants that put money here
    firmness: str               # firm, likely, uncertain, or generic
    reason: str


@dataclass(frozen=True)
class Recommendation:
    lines: tuple[Line, ...]
    total: float
    generic: bool                 # True when the owner skipped the spending question
    target_used: tuple[float, ...]  # log this: the split the advice aimed at
    naive: dict[str, float]       # log this: a plain split in proportion to current spending
    shortfall: dict[str, float]   # each bucket's share of the total shortfall
    open_buckets: frozenset[str] = field(default_factory=frozenset)  # where unrestricted money may go


# ---------------------------------------------------------------------------
# Target belief and learning
# ---------------------------------------------------------------------------
@dataclass(frozen=True)
class TargetBelief:
    sector: str
    mean: tuple[float, ...]
    strength: float  # evidence behind the mean, counted in businesses
    active: bool     # True once the segment has data; switches on Thompson sampling
    segment: str

    @classmethod
    def from_industry(cls, sector: str) -> TargetBelief:
        return cls(sector, tuple(industry_average(sector)), PRIOR_WEIGHT, False, prior_key(sector))

    def choose(self, rng: np.random.Generator) -> np.ndarray:
        """The target to allocate against: the mean, or a Thompson draw once active.

        Draws are kept inside the sector's no-flag range so exploration never
        recommends a split the gate itself would question.
        """
        mean = np.asarray(self.mean)
        if not self.active:
            return mean
        low, high = typical_range(self.sector)
        alpha = np.maximum(mean, FLOOR) * self.strength
        for _ in range(THOMPSON_TRIES):
            draw = rng.dirichlet(alpha)
            if np.all((draw >= low) & (draw <= high)):
                return draw
        return mean


@dataclass(frozen=True)
class Record:
    """One business's answers, saved for learning. `shares` follows CATEGORIES and sums to 1."""

    sector: str
    employees: int
    shares: tuple[float, ...]
    revenue_trend: RevenueTrend
    profit_status: ProfitStatus
    source: Literal["intake", "checkin"] = "intake"
    followed: bool = False

    def __post_init__(self):
        _check_sector(self.sector)
        _check_employees(self.employees)
        s = np.asarray(self.shares, dtype=float)
        if s.shape != (K,) or (s < 0).any() or not np.isclose(s.sum(), 1.0):
            raise ValueError("shares must be five non-negative fractions summing to 1")
        if self.revenue_trend not in _TRENDS or self.profit_status not in _PROFITS:
            raise ValueError("a record needs both performance answers")
        if self.source not in ("intake", "checkin"):
            raise ValueError("source must be 'intake' or 'checkin'")


def doing_well(record: Record) -> bool:
    return record.profit_status == "making" and record.revenue_trend in ("up", "flat")


def size_band(employees: int) -> str:
    for low, high, label in SIZE_BANDS:
        if employees >= low and (high is None or employees <= high):
            return label
    raise ValueError("employees must be at least 1")


def record_from_intake(intake: Intake) -> Record | None:
    """The intake as a learning record, or None if the owner skipped what learning needs."""
    if intake.spending is None or intake.revenue_trend is None or intake.profit_status is None:
        return None
    dollars = _dollars(intake.spending)
    if (dollars < 0).any() or dollars.sum() <= 0:
        return None
    return Record(intake.sector, intake.employees, tuple(dollars / dollars.sum()),
                  intake.revenue_trend, intake.profit_status)


def record_from_checkin(intake: Intake, recommendation: Recommendation,
                        revenue_trend: RevenueTrend, profit_status: ProfitStatus,
                        followed: bool) -> Record | None:
    """A one-year check-in as a learning record.

    The split credited to the business is last year's spending plus the grant,
    placed as recommended if they followed the advice and spread like their
    existing spending if they did not.
    """
    if intake.spending is None:
        return None
    dollars = _dollars(intake.spending)
    if followed:
        dollars = dollars + np.array([line.dollars for line in recommendation.lines])
    return Record(intake.sector, intake.employees, tuple(dollars / dollars.sum()),
                  revenue_trend, profit_status, "checkin", followed)


def learn_target(sector: str, employees: int, records: Sequence[Record]) -> TargetBelief:
    """The target for this business's segment, learned from saved records.

    A size band gets its own target once it has MIN_DOING_WELL businesses doing
    well; until then the whole sector is used, standardized by size so that
    "doing well" is not just "being bigger". Check-ins outrank the
    cross-section, and the halfway cap lifts only when the two agree.
    """
    _check_sector(sector)
    t0 = industry_average(sector)
    pool = [r for r in records if r.sector == sector]
    band = size_band(employees)
    in_band = [r for r in pool if size_band(r.employees) == band]
    if sum(1 for r in in_band if r.source == "intake" and doing_well(r)) >= MIN_DOING_WELL:
        use, standardize, segment = in_band, False, f"{sector}, {band} staff"
    else:
        use, standardize, segment = pool, True, sector

    cross = _evidence([r for r in use if r.source == "intake"], t0, standardize)
    check = _evidence([r for r in use if r.source == "checkin"], t0, standardize)
    if cross is None and check is None:
        return TargetBelief(sector, tuple(t0), PRIOR_WEIGHT, False, segment)

    if check is not None:
        evidence, n = check
        confirmed = cross is not None and float(np.dot(evidence - t0, cross[0] - t0)) > 0
    else:
        evidence, n = cross
        confirmed = False
    step = min(n / (n + PRIOR_WEIGHT), 1.0 if confirmed else UNCONFIRMED_CAP)
    mean = t0 + step * (evidence - t0)
    return TargetBelief(sector, tuple(mean), PRIOR_WEIGHT + n, True, segment)


def _evidence(records, t0, standardize):
    """Mean split of the businesses doing well, or None below the minimum count."""
    well = [r for r in records if doing_well(r)]
    if len(well) < MIN_DOING_WELL:
        return None
    if not standardize:
        return _weighted_mean(well), len(well)
    # Weight each size band by its share of all businesses, not of the ones doing
    # well, so a segment where big firms do better does not just learn "be big".
    counts = Counter(size_band(r.employees) for r in records)
    total = sum(counts.values())
    mean = np.zeros(K)
    for band, count in counts.items():
        members = [r for r in well if size_band(r.employees) == band]
        mean += (count / total) * (_weighted_mean(members) if members else t0)
    return mean, len(well)


def _weighted_mean(records):
    shares = np.array([r.shares for r in records])
    weights = np.array([FOLLOWED_WEIGHT if r.source == "checkin" and r.followed else 1.0 for r in records])
    return weights @ shares / weights.sum()


# ---------------------------------------------------------------------------
# Allocation
# ---------------------------------------------------------------------------
def _allocate(spend, current, target, amounts, masks):
    """Core rule, vectorized over N scenarios at once.

    spend: last year's total spending. current, target: (N, K) splits.
    amounts: (G,) grant dollars. masks: (G, K) where each grant may go.
    Returns (need_part, spare_part), each (N, G, K): money that closed a
    shortfall, and money left after every reachable shortfall was closed.
    """
    n, g_count = current.shape[0], len(amounts)
    need = np.maximum(0.0, target * (spend + amounts.sum()) - spend * current)
    need_part = np.zeros((n, g_count, K))
    spare_part = np.zeros((n, g_count, K))
    # Narrowest grants first, so flexible money is not spent where restricted money could have gone.
    order = sorted(range(g_count), key=lambda g: (int(masks[g].sum()), g))
    for g in order:
        mask = masks[g]
        left = np.full(n, float(amounts[g]))
        if mask[COMPLIANCE]:
            take = np.minimum(left, need[:, COMPLIANCE])
            need_part[:, g, COMPLIANCE] = take
            need[:, COMPLIANCE] -= take
            left -= take
        reachable = need * mask
        total = reachable.sum(axis=1)
        scale = np.minimum(1.0, np.divide(left, total, out=np.zeros(n), where=total > 0))
        give = reachable * scale[:, None]
        need_part[:, g] += give
        need -= give
        left = np.maximum(0.0, left - give.sum(axis=1))
        weights = np.where(mask, np.maximum(target, 1e-12), 0.0)  # positive wherever the grant may go
        spare_part[:, g] = left[:, None] * weights / weights.sum(axis=1, keepdims=True)
    return need_part, spare_part


def _masks(grants, closed):
    """Where each grant may go. Restricted grants follow their restriction; unrestricted
    money never goes to payroll or to buckets closed for this business."""
    masks = np.zeros((len(grants), K), dtype=bool)
    open_ = [i for i in range(K) if i != PAYROLL and CATEGORIES[i] not in closed]
    if not open_:  # every bucket closed: fall back to the payroll rule alone
        open_ = [i for i in range(K) if i != PAYROLL]
    for g, grant in enumerate(grants):
        if grant.allowed is None:
            masks[g, open_] = True
        else:
            masks[g, [CATEGORIES.index(c) for c in grant.allowed]] = True
    return masks, frozenset(CATEGORIES[i] for i in open_)


def _round_cents(values, total):
    """Round non-negative dollar amounts to whole cents (largest remainder) so they add up to
    exactly `total`. Returns integer cents; money stays in integers until it is displayed."""
    cents = np.asarray(values, dtype=float) * 100
    floors = np.floor(cents).astype(np.int64)
    short = int(round(total * 100)) - int(floors.sum())
    if not 0 <= short <= len(floors):
        raise RuntimeError("rounding invariant broken: allocation does not sum to the grant")
    floors[np.argsort(floors - cents, kind="stable")[:short]] += 1
    return floors


def _dollars(spending):
    return np.array([float(spending[c]) for c in CATEGORIES])


def recommend(intake: Intake, grants: Sequence[Grant], *,
              deliberate: frozenset[str] | set[str] = frozenset(),
              belief: TargetBelief | None = None,
              rng: np.random.Generator | None = None) -> Rejected | NeedsConfirmation | Recommendation:
    """Split the grants across the five buckets.

    deliberate: buckets the owner confirmed are unusual on purpose. Every flag
                must be in here before a recommendation is returned, and no
                unrestricted money is pushed into these buckets.
    belief:     the learned target for this business's segment (learn_target);
                defaults to the industry average.
    rng:        source for Thompson draws. Firmness labels use a fixed seed.
    """
    grants = tuple(grants)
    if not grants:
        raise ValueError("need at least one grant; use a hypothetical amount if the owner has none yet")
    if len({g.name for g in grants}) != len(grants):
        raise ValueError("grant names must be unique")
    deliberate = frozenset(deliberate)
    _check_categories(deliberate, "deliberate")
    belief = belief or TargetBelief.from_industry(intake.sector)
    if belief.sector != intake.sector:
        raise ValueError("belief was learned for a different sector")

    amounts = np.array([g.amount for g in grants], dtype=float)
    grant_total = float(amounts.sum())
    target = belief.choose(rng or np.random.default_rng())
    average = industry_average(intake.sector)

    if intake.spending is None:
        spend, current, reported = 0.0, average, None
    else:
        dollars = _dollars(intake.spending)
        if (dollars < 0).any():
            return Rejected(("Spending amounts can't be negative.",))
        spend = float(dollars.sum())
        if spend <= 0:
            return Rejected(("Enter last year's spending in at least one bucket, or skip the question.",))
        reported = dollars / spend
        p = rarity(reported, intake.sector)
        extreme = [CATEGORIES[i] for i in np.flatnonzero(p < REJECT_BELOW)]
        if len(extreme) >= REJECT_MIN_BUCKETS:
            return Rejected((
                f"These figures are far outside anything typical for {SECTOR_NOUN[prior_key(intake.sector)]}: "
                f"{', '.join(CATEGORY_LABELS[c].lower() for c in extreme)}. Check that each amount is last year's dollars, entered in the right bucket.",))
        pending = tuple(f for f in _flags(reported, p, intake.sector) if f.category not in deliberate)
        if pending:
            return NeedsConfirmation(pending)
        if intake.from_books:
            current = reported
        else:
            current = ESTIMATE_OWN_WEIGHT * reported + (1 - ESTIMATE_OWN_WEIGHT) * average

    closed = set(deliberate)
    if intake.revenue_trend == "down":
        closed.add("direct")
    masks, open_buckets = _masks(grants, closed)

    need_part, spare_part = _allocate(spend, current[None], target[None], amounts, masks)
    need_part, spare_part = need_part[0], spare_part[0]
    per_grant = np.array([_round_cents(need_part[g] + spare_part[g], amounts[g]) for g in range(len(grants))])
    per_bucket = per_grant.sum(axis=0)  # integer cents
    funded = per_bucket >= FUNDED_MIN_SHARE * grant_total * 100

    if reported is None:
        firmness = ["generic"] * K
    else:
        precision = BOOKS_PRECISION if intake.from_books else ESTIMATE_PRECISION
        firmness = _firmness(spend, current, precision, target, amounts, masks, funded)

    reasons = _reasons(intake, grants, reported, target, need_part.sum(axis=0), spare_part.sum(axis=0),
                       per_grant, funded, closed, deliberate)

    lines = tuple(
        Line(CATEGORIES[i], per_bucket[i] / 100,
             {grants[g].name: per_grant[g, i] / 100 for g in range(len(grants)) if per_grant[g, i] > 0},
             firmness[i], reasons[i])
        for i in range(K))
    raw_need = np.maximum(0.0, target * (spend + grant_total) - spend * current)
    shortfall = raw_need / raw_need.sum() if raw_need.sum() > 0 else np.zeros(K)
    naive = _round_cents(grant_total * (average if reported is None else reported), grant_total) / 100
    return Recommendation(
        lines=lines,
        total=grant_total,
        generic=reported is None,
        target_used=tuple(float(x) for x in target),
        naive=dict(zip(CATEGORIES, map(float, naive))),
        shortfall=dict(zip(CATEGORIES, map(float, shortfall))),
        open_buckets=open_buckets,
    )


def grant_fit(grant: Grant, recommendation: Recommendation) -> float:
    """Share of this business's shortfall a grant is allowed to pay for, from 0 to 1.

    Part 1 can use this to move grants that fund the business's shortfalls up its ranking.
    """
    reach = recommendation.open_buckets if grant.allowed is None else grant.allowed
    return float(sum(recommendation.shortfall[c] for c in reach))


def _firmness(spend, current, precision, target, amounts, masks, funded_point):
    """How often each bucket's funded-or-not status survives jiggling the owner's figures."""
    rng = np.random.default_rng(FIRMNESS_SEED)
    currents = rng.dirichlet(np.maximum(current, FLOOR) * precision, FIRMNESS_DRAWS)
    targets = np.broadcast_to(target, currents.shape)
    need_part, spare_part = _allocate(spend, currents, targets, amounts, masks)
    funded = (need_part + spare_part).sum(axis=1) >= FUNDED_MIN_SHARE * amounts.sum()
    agreement = (funded == funded_point).mean(axis=0)
    return ["firm" if a >= FIRM_AT else "likely" if a >= LIKELY_AT else "uncertain" for a in agreement]


# ---------------------------------------------------------------------------
# Reasons shown to the owner
# ---------------------------------------------------------------------------
def _reasons(intake, grants, reported, target, need_by_bucket, spare_by_bucket, per_grant,
             funded, closed, deliberate):
    noun = SECTOR_NOUN[prior_key(intake.sector)]
    restricted_payers = [
        [grants[g].name for g in range(len(grants)) if grants[g].allowed is not None and per_grant[g, i] > 0]
        for i in range(K)
    ]
    reasons = []
    for i, name in enumerate(CATEGORIES):
        amount = "under 1%" if target[i] < 0.01 else f"about {_pct(target[i])}"
        usual = f"{noun[0].upper()}{noun[1:]} usually spend {amount} here"
        paid_by = f" Paid from {_join(restricted_payers[i])}." if restricted_payers[i] else ""

        if reported is None:
            if i == PAYROLL and not funded[i]:
                text = ("One-time money should not pay ongoing wages, because the job outlasts the grant. "
                        "Look for wage programs among your matched grants.")
            else:
                text = f"Without your own figures, this follows the usual split for {noun}."
            reasons.append(text + paid_by)
            continue

        you = f"You are at {_pct(reported[i])}"
        below = reported[i] < target[i]
        from_open = any(grants[g].allowed is None and per_grant[g, i] > 0 for g in range(len(grants)))
        if funded[i] and not from_open:
            text = f"{usual}. {you}. Only grants restricted to this bucket are placed here."
        elif funded[i] and need_by_bucket[i] >= spare_by_bucket[i]:
            text = f"{usual}. {you}."
            if i == COMPLIANCE:
                text += " Compliance is covered first, because falling short here can shut a business down."
            elif i == OVERHEAD:
                text += " If you keep this low on purpose, such as working from home, mark it and it will be left alone."
            elif i == DIRECT:
                text += (" With revenue steady or growing, that most likely means you are under-stocked, "
                         "one of the best uses of this money." if intake.revenue_trend in ("up", "flat") else
                         " This assumes demand is steady. If revenue is falling, say so and this changes.")
        elif funded[i]:
            text = (f"Every bucket this money can pay for is already at or above usual, so it is spread in "
                    f"the usual proportions for {noun}.")
        elif i == PAYROLL and below:
            text = (f"{usual}. {you}. One-time money should not pay ongoing wages, because the job outlasts "
                    f"the grant. Look for wage programs among your matched grants.")
        elif i == DIRECT and below and "direct" in closed and name not in deliberate:
            text = (f"{usual}. {you}. With revenue falling, that most likely reflects weaker demand rather "
                    f"than under-stocking, and more stock would not fix it, so open-ended grant money stays out.")
        elif name in deliberate:
            text = "You marked this level as deliberate, so no open-ended grant money is pushed here."
        elif not below:
            text = f"{usual}. {you}, already at or above that."
        else:
            text = f"{usual}. {you}. The gap is small next to the others, so it gets little of this grant."
        reasons.append(text + paid_by)
    return reasons


def _pct(x):
    x = float(x)
    if x <= 0:
        return "0%"
    if x < 0.01:
        return "under 1%"
    return f"{round(x * 100)}%"


def _odds(p):
    if p <= 1e-6:
        return "fewer than 1 in a million businesses"
    n = 1 / p
    magnitude = int(np.floor(np.log10(n)))
    rounded = round(n, 1 - magnitude) if magnitude >= 1 else round(n)  # two significant figures
    return f"about 1 in {rounded:,.0f} businesses"


def _join(names):
    return names[0] if len(names) == 1 else ", ".join(names[:-1]) + " and " + names[-1]


def format_result(result: Rejected | NeedsConfirmation | Recommendation) -> str:
    """Plain-text rendering, for notebooks and logs."""
    if isinstance(result, Rejected):
        return "Not accepted:\n" + "\n".join(f"  {r}" for r in result.reasons)
    if isinstance(result, NeedsConfirmation):
        return "Please confirm:\n" + "\n".join(f"  {f.message}" for f in result.flags)
    rows = [f"Grant money: ${result.total:,.2f}" + ("  (generic: no spending entered)" if result.generic else "")]
    for line in result.lines:
        rows.append(f"  {line.category:<14}${line.dollars:>12,.2f}   {line.firmness}")
        rows.append(f"      {line.reason}")
    return "\n".join(rows)