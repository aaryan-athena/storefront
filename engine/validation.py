"""Checks applied to every program before it is used or saved (bundled data, seeding and admin edits).

Ported from the assertions at the end of the notebook's data cell, returning messages instead of
raising so the admin panel can show them next to the form.
"""

import datetime
import re

from .allocator import CATEGORIES
from .clock import _moment
from .data import (AGE_BANDS, EXPENSES, MUNICIPALITIES, ORG_TYPES, OWNERSHIP, PLACES, PREMISES,
                   REVENUE_BANDS, SECTORS, STATUS_TEXT)

RULE_KEYS = {"org_types", "regions", "toronto_only", "southern_ontario", "fte_max", "fte_min",
             "years_operating_max", "years_operating_min", "sectors", "ownership_any", "age_bands",
             "student_required", "not_student", "expense_any", "premises_exclude", "premises_only",
             "owns_building", "revenue_max_band", "revenue_min_band", "municipalities", "not_municipalities",
             "rural_only", "rural_or_small_town", "places", "no_local_programs"}
REGIONS = {"Eastern Ontario", "Central Ontario", "Toronto", "Southwestern Ontario", "Northern Ontario"}

_LIST_VOCAB = {
    "org_types": ORG_TYPES, "sectors": SECTORS, "expense_any": EXPENSES, "ownership_any": OWNERSHIP,
    "age_bands": AGE_BANDS, "premises_exclude": PREMISES, "premises_only": PREMISES,
    "municipalities": MUNICIPALITIES, "not_municipalities": MUNICIPALITIES, "places": PLACES,
    "regions": REGIONS,
}
_INT_KEYS = {"fte_max", "fte_min", "years_operating_max", "years_operating_min"}
_BOOL_KEYS = {"toronto_only", "southern_ontario", "student_required", "not_student", "owns_building",
              "rural_only", "rural_or_small_town", "no_local_programs"}
_BAND_KEYS = {"revenue_max_band", "revenue_min_band"}

ID_RE = re.compile(r"^[a-z0-9_]{2,80}$")
TEXT_FIELDS = ("name", "body", "level", "instrument", "how_you_get_it", "amount_text", "url")
STATUSES = tuple(STATUS_TEXT)


def validate_rules(rules):
    errors = []
    if not isinstance(rules, dict):
        return ["Rules must be an object."]
    unknown = set(rules) - RULE_KEYS
    if unknown:
        errors.append("Unknown rule keys: " + ", ".join(sorted(unknown)))
    for key, value in rules.items():
        if key in _LIST_VOCAB:
            if not isinstance(value, list) or not value:
                errors.append(f"{key} must be a non-empty list.")
            else:
                bad = [v for v in value if v not in _LIST_VOCAB[key]]
                if bad:
                    errors.append(f"{key} has unknown values: {', '.join(map(str, bad))}")
        elif key in _INT_KEYS:
            if isinstance(value, bool) or not isinstance(value, int) or value < 0:
                errors.append(f"{key} must be a whole number, 0 or more.")
        elif key in _BOOL_KEYS:
            if not isinstance(value, bool):
                errors.append(f"{key} must be true or false.")
        elif key in _BAND_KEYS:
            if value not in REVENUE_BANDS:
                errors.append(f"{key} must be one of: {', '.join(REVENUE_BANDS)}")
    return errors


def validate_dates(dates):
    errors = []
    if dates in (None, {}):
        return errors
    if not isinstance(dates, dict) or set(dates) - {"windows", "deadlines"}:
        return ['Dates may only contain "windows" and "deadlines".']
    for i, w in enumerate(dates.get("windows") or [], 1):
        if not isinstance(w, dict):
            errors.append(f"Window {i} must have opens and closes.")
            continue
        try:
            od = _moment(w.get("opens"), False)[0]
            cd = _moment(w.get("closes"), True)[0]
        except (TypeError, ValueError):
            errors.append(f"Window {i} has a date that is not YYYY-MM-DD or YYYY-MM-DDTHH:MM.")
            continue
        if od is None and cd is None:
            errors.append(f"Window {i} needs an opening date, a closing date, or both.")
        elif od is not None and cd is not None and od > cd:
            errors.append(f"Window {i} opens after it closes.")
    for md in dates.get("deadlines") or []:
        try:
            if not re.fullmatch(r"\d\d-\d\d", str(md)):
                raise ValueError
            datetime.date(2028, int(md[:2]), int(md[3:]))  # 2028 is a leap year, so 02-29 passes
        except ValueError:
            errors.append(f"Deadline {md!r} must be a real month and day written MM-DD.")
    return errors


def validate_grant(g):
    """Return a list of human-readable problems with a program document (empty when valid)."""
    errors = []
    if not ID_RE.match(str(g.get("id", ""))):
        errors.append("ID must be 2-80 characters: lowercase letters, digits and underscores.")
    for f in TEXT_FIELDS:
        if not isinstance(g.get(f), str) or not g.get(f).strip():
            errors.append(f"{f.replace('_', ' ').capitalize()} is required.")
    url = g.get("url") or ""
    if url and not re.match(r"^https?://", url):
        errors.append("URL must start with http:// or https://.")
    if g.get("status") not in STATUSES:
        errors.append(f"Status must be one of: {', '.join(STATUSES)}.")
    ta = g.get("typical_amount")
    if isinstance(ta, bool) or not isinstance(ta, (int, float)) or ta < 0:
        errors.append("Typical amount must be a number, 0 or more.")
    eh = g.get("effort_hours")
    if isinstance(eh, bool) or not isinstance(eh, (int, float)) or eh <= 0:
        errors.append("Effort hours must be a number above 0.")
    ap = g.get("approval_prior")
    if isinstance(ap, bool) or not isinstance(ap, (int, float)) or not 0 <= ap <= 1:
        errors.append("Approval prior must be between 0 and 1.")
    cf = g.get("check_first")
    if not isinstance(cf, list) or not all(isinstance(c, str) for c in cf):
        errors.append("Confirm-before-applying must be a list of sentences.")
    errors += validate_rules(g.get("rules"))
    errors += validate_dates(g.get("dates"))
    allowed = g.get("allowed_buckets")
    if allowed is not None:
        if not isinstance(allowed, list) or not allowed or set(allowed) - set(CATEGORIES):
            errors.append("Stage 2 buckets must be a non-empty list of: " + ", ".join(CATEGORIES) + " (or empty for any).")
    if not isinstance(g.get("active", True), bool):
        errors.append("Active must be true or false.")
    return errors
