"""JSON adapter for the grant allocator (Part 2).

Turns a request body into an Intake and Grants, runs `recommend`, and turns the result back into
plain JSON. Field-level problems come back as `errors[]` (the same shape /api/match uses), so the
form can point at the exact input; statistical problems come back as the allocator's own
`rejected` / `confirm` results.
"""

from __future__ import annotations

import math
from typing import Callable

from .allocator import (CATEGORIES, CATEGORY_LABELS, Grant, Intake, NeedsConfirmation, Record, Rejected,
                        TargetBelief, recommend, record_from_intake)

MAX_GRANTS = 10
MAX_AMOUNT = 1_000_000_000      # per grant and per spending bucket
MAX_EMPLOYEES = 100_000
TRENDS = ("up", "flat", "down")
PROFITS = ("making", "breaking_even", "losing")


def _number(value):
    """A finite float from a JSON number or a string like "12,500.50"; None when blank or invalid."""
    if value is None or isinstance(value, bool):
        return None
    if isinstance(value, str):
        value = value.replace(",", "").replace("$", "").strip()
        if not value:
            return None
    try:
        x = float(value)
    except (TypeError, ValueError):
        return None
    return x if math.isfinite(x) else None


def _blank(value):
    return value is None or (isinstance(value, str) and not value.strip())


def parse(payload: dict, sectors: dict) -> tuple[dict | None, list[dict]]:
    """Validate the request. Returns (parsed, errors); parsed is None when there are errors."""
    errors: list[dict] = []

    def err(field, message):
        errors.append({"field": field, "message": message})

    # ---- the money ----
    raw_grants = payload.get("grants")
    if not isinstance(raw_grants, list) or not raw_grants:
        raw_grants = [{}]
    if len(raw_grants) > MAX_GRANTS:
        err("grants", f"Enter at most {MAX_GRANTS} separate amounts.")
        raw_grants = raw_grants[:MAX_GRANTS]

    grants, seen = [], set()
    for i, g in enumerate(raw_grants):
        g = g if isinstance(g, dict) else {}
        name = str(g.get("name") or "").strip()[:80] or f"Amount {i + 1}"
        base, n = name, 2
        while name in seen:  # the allocator needs unique names
            name, n = f"{base} ({n})", n + 1
        seen.add(name)

        amount = _number(g.get("amount"))
        if amount is None:
            err(f"amount-{i}", f"Enter {_which(i, len(raw_grants))}amount to allocate, in dollars.")
        elif amount <= 0:
            err(f"amount-{i}", "The amount to allocate must be more than zero.")
        elif amount > MAX_AMOUNT:
            err(f"amount-{i}", "That amount is larger than this tool can split.")
        elif round(amount, 2) != amount:
            amount = round(amount, 2)

        allowed = None
        if g.get("restricted"):
            picked = [c for c in (g.get("allowed") or []) if c in CATEGORIES]
            if not picked:
                err(f"allowed-{i}", f"Tick at least one cost {_which(i, len(raw_grants))}money may pay for, "
                                    "or choose “it can pay for anything”.")
            else:
                allowed = frozenset(picked)
        grants.append({"name": name, "amount": amount, "allowed": allowed})

    # ---- the business ----
    sector = payload.get("sector") or ""
    if sector not in sectors:
        err("sector", "Select the principal activity.")

    employees = _number(payload.get("employees"))
    if employees is None or employees < 1:
        err("employees", "Enter the number of people working in the business, counting the owner. "
                         "This must be at least one.")
    elif employees > MAX_EMPLOYEES:
        err("employees", "Enter a number of people below 100,000.")
    else:
        employees = max(1, round(employees))

    # ---- last year's spending (optional) ----
    raw_spending = payload.get("spending")
    spending = None
    if isinstance(raw_spending, dict) and any(not _blank(raw_spending.get(c)) for c in CATEGORIES):
        spending = {}
        for c in CATEGORIES:
            v = raw_spending.get(c)
            x = 0.0 if _blank(v) else _number(v)
            if x is None:
                err(f"spend-{c}", f"Enter {CATEGORY_LABELS[c].lower()} spending as a dollar amount, or leave it empty.")
            elif x < 0:
                err(f"spend-{c}", f"{CATEGORY_LABELS[c]} spending can't be negative.")
            elif x > MAX_AMOUNT:
                err(f"spend-{c}", f"That {CATEGORY_LABELS[c].lower()} figure is larger than this tool can handle.")
            else:
                spending[c] = x
        if not errors and sum(spending.values()) <= 0:
            err("spending", "Enter last year's spending in at least one category, or leave them all empty.")

    trend = payload.get("revenue_trend") or None
    profit = payload.get("profit_status") or None
    if trend not in (None, *TRENDS):
        err("revenue_trend", "Choose how revenue compares with last year.")
    if profit not in (None, *PROFITS):
        err("profit_status", "Choose how the business is doing right now.")

    deliberate = frozenset(c for c in (payload.get("deliberate") or []) if c in CATEGORIES)

    if errors:
        return None, errors
    return {
        "intake": Intake(sector=sector, employees=int(employees), spending=spending,
                         from_books=payload.get("from_books") is True,
                         revenue_trend=trend, profit_status=profit),
        "grants": [Grant(g["name"], g["amount"], g["allowed"]) for g in grants],
        "deliberate": deliberate,
    }, []


def _which(i, count):
    return "" if count == 1 else f"amount {i + 1}: the "


def run(payload: dict, sectors: dict,
        belief_for: Callable[[str, int], TargetBelief] | None = None) -> tuple[dict, Record | None]:
    """Validate and allocate. Returns (response, learning record or None)."""
    parsed, errors = parse(payload, sectors)
    if errors:
        return {"status": "invalid", "errors": errors}, None

    intake, grants = parsed["intake"], parsed["grants"]
    belief = belief_for(intake.sector, intake.employees) if belief_for else None
    result = recommend(intake, grants, deliberate=parsed["deliberate"], belief=belief)

    if isinstance(result, Rejected):
        return {"status": "rejected", "reasons": list(result.reasons)}, None
    if isinstance(result, NeedsConfirmation):
        return {"status": "confirm", "flags": [{
            "category": f.category,
            "label": CATEGORY_LABELS[f.category],
            "reported": f.reported,
            "typical_low": f.typical_low,
            "typical_high": f.typical_high,
            "chance": f.chance,
            "message": f.message,
        } for f in result.flags]}, None

    total = result.total
    response = {
        "status": "ok",
        "total": total,
        "generic": result.generic,
        "learned": bool(belief and belief.active),
        "segment": belief.segment if belief else None,
        "open_buckets": [c for c in CATEGORIES if c in result.open_buckets],
        "grants": [{"name": g.name, "amount": g.amount,
                    "allowed": None if g.allowed is None else [c for c in CATEGORIES if c in g.allowed]}
                   for g in grants],
        "lines": [{
            "category": line.category,
            "label": CATEGORY_LABELS[line.category],
            "dollars": line.dollars,
            "share": line.dollars / total if total else 0.0,
            "target_share": result.target_used[i],
            "by_grant": [{"name": k, "dollars": v} for k, v in line.by_grant.items()],
            "firmness": line.firmness,
            "reason": line.reason,
        } for i, line in enumerate(result.lines)],
        "deliberate": sorted(parsed["deliberate"]),
    }
    return response, record_from_intake(intake)
