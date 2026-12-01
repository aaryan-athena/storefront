"""Web adapter for Storefront Stage 2 (the grant allocator in allocator.py).

The allocator's Bayesian priors exist only for the six cost-table columns in PRIOR_SHARES, so the
Stage 2 industry question offers exactly those six, not the twelve Stage 1 sectors.
"""

import math

import numpy as np

from .allocator import (CATEGORIES, CATEGORY_LABELS, PRIOR_SHARES, Grant, Intake, NeedsConfirmation,
                        Recommendation, Rejected, TargetBelief, record_from_intake, recommend, typical_range)

# The Stage 2 industry dropdown. Keys are PRIOR_SHARES columns; order is the order shown.
STAGE2_SECTORS = {
    "professional": "Professional (Business) Services",
    "personal_svc": "Professional/Personal Services",
    "tourism":      "Tourism/accommodations/travel",
    "retail":       "Shop/Retail",
    "food_service": "Restaurant/food service",
    "other":        "Other",
}
assert set(STAGE2_SECTORS) == set(PRIOR_SHARES), "Stage 2 options must match the cost-table columns"

# Labels come from the allocator so its messages and the page agree; descriptions from origin/main.
BUCKETS = {
    "payroll":       (CATEGORY_LABELS["payroll"], "Wages, salaries, benefits and payroll taxes."),
    "compliance":    (CATEGORY_LABELS["compliance"], "Insurance, licences, permits, inspections, accounting and legal filings."),
    "overhead":      (CATEGORY_LABELS["overhead"], "Rent, utilities, phone and internet, software, repairs and upkeep."),
    "direct":        (CATEGORY_LABELS["direct"], "Stock, ingredients, parts and supplies that go into what you sell."),
    "discretionary": (CATEGORY_LABELS["discretionary"], "Marketing, training, events, upgrades: spending you could defer."),
}
assert tuple(BUCKETS) == CATEGORIES

TRENDS = {"up": "Higher", "flat": "About the same", "down": "Lower"}
PROFITS = {"making": "Making a profit", "breaking_even": "Breaking even", "losing": "Losing money"}

MAX_GRANTS = 25
MAX_AMOUNT = 50_000_000


def default_sector(stage1_sector):
    """Pre-select the Stage 2 industry from a Stage 1 answer; the owner can change it."""
    return stage1_sector if stage1_sector in STAGE2_SECTORS else "other"


def _num(v):
    if v is None or (isinstance(v, str) and not v.strip()):
        return None
    if isinstance(v, bool):
        raise ValueError
    x = float(v)
    if not math.isfinite(x):
        raise ValueError
    return x


def parse_allocation(p, programs_by_id):
    """Validate a raw payload. Returns (intake, grants, deliberate, errors)."""
    errors = []
    sector = p.get("sector")
    if sector not in STAGE2_SECTORS:
        errors.append(("sector", "Choose the industry that best describes the business."))
    try:
        employees = int(p.get("employees"))
        if employees < 1 or employees > 100_000:
            raise ValueError
    except (TypeError, ValueError):
        employees = None
        errors.append(("employees", "Enter the number of people working in the business, at least one."))

    spending = None
    raw = p.get("spending") if isinstance(p.get("spending"), dict) else {}
    try:
        values = {c: _num(raw.get(c)) for c in CATEGORIES}
        if any(v is not None for v in values.values()):
            spending = {c: (v or 0.0) for c, v in values.items()}
            if any(v < 0 or v > 1e10 for v in spending.values()):
                raise ValueError
    except (TypeError, ValueError):
        errors.append(("spending", "Spending amounts must be dollar figures, 0 or more."))

    trend = p.get("revenue_trend") or None
    profit = p.get("profit_status") or None
    if trend not in (None, *TRENDS):
        errors.append(("revenue_trend", "Choose how revenue compares with last year."))
    if profit not in (None, *PROFITS):
        errors.append(("profit_status", "Choose whether the business is making a profit."))

    grants, names = [], set()
    items = p.get("grants") if isinstance(p.get("grants"), list) else []
    if len(items) > MAX_GRANTS:
        errors.append(("grants", f"Choose at most {MAX_GRANTS} grants."))
        items = []
    for item in items:
        if not isinstance(item, dict):
            continue
        try:
            amount = _num(item.get("amount"))
        except (TypeError, ValueError):
            amount = None
        if amount is None or amount <= 0 or amount > MAX_AMOUNT:
            errors.append(("grants", "Each grant needs an amount above $0."))
            continue
        prog = programs_by_id.get(item.get("id")) if item.get("id") else None
        if item.get("id") and not prog:
            errors.append(("grants", "One of the chosen grants is no longer available. Re-run the assessment."))
            continue
        name = prog["name"] if prog else (str(item.get("name") or "").strip()[:120] or "Grant")
        base, n = name, 2
        while name in names:
            name, n = f"{base} ({n})", n + 1
        names.add(name)
        allowed = prog.get("allowed_buckets") if prog else None
        grants.append(Grant(name, round(amount, 2), frozenset(allowed) if allowed else None))
    if not grants and not any(f == "grants" for f, _ in errors):
        errors.append(("grants", "Choose at least one grant, or enter a hypothetical amount."))

    deliberate = {d for d in (p.get("deliberate") or []) if d in CATEGORIES}
    if errors:
        return None, None, None, errors
    intake = Intake(sector, employees, spending, bool(p.get("from_books")), trend, profit)
    return intake, grants, deliberate, []


def serialize(result, intake, belief=None):
    if isinstance(result, Rejected):
        return {"kind": "rejected", "reasons": list(result.reasons)}
    if isinstance(result, NeedsConfirmation):
        return {"kind": "confirm", "flags": [
            {"category": f.category, "label": BUCKETS[f.category][0], "reported": f.reported,
             "typical_low": f.typical_low, "typical_high": f.typical_high, "chance": f.chance,
             "message": f.message} for f in result.flags]}
    assert isinstance(result, Recommendation)
    low, high = typical_range(intake.sector)
    return {
        "kind": "recommendation",
        "total": result.total,
        "generic": result.generic,
        "sector": intake.sector,
        "sector_label": STAGE2_SECTORS[intake.sector],
        "lines": [{
            "category": line.category, "label": BUCKETS[line.category][0], "dollars": line.dollars,
            "share": (line.dollars / result.total) if result.total else 0.0,
            "by_grant": line.by_grant, "firmness": line.firmness, "reason": line.reason,
        } for line in result.lines],
        "target": dict(zip(CATEGORIES, result.target_used)),
        "learned": bool(belief and belief.active),
        "segment": belief.segment if belief else intake.sector,
        "typical": {c: [float(low[i]), float(high[i])] for i, c in enumerate(CATEGORIES)},
    }


def run_allocation(payload, programs_by_id, belief_for=None):
    """Returns (response, learning record or None). The record exists only when the owner gave
    spending and both performance answers; the caller decides whether to keep it (opt-in)."""
    intake, grants, deliberate, errors = parse_allocation(payload or {}, programs_by_id)
    if errors:
        return {"errors": [{"field": f, "message": m} for f, m in errors]}, None
    belief = belief_for(intake.sector, intake.employees) if belief_for else TargetBelief.from_industry(intake.sector)
    result = recommend(intake, grants, deliberate=deliberate, belief=belief, rng=np.random.default_rng())
    response = serialize(result, intake, belief)
    record = record_from_intake(intake) if isinstance(result, Recommendation) else None
    return response, record
