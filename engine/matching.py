"""Storefront matching engine.

Every rule must pass for a program to match. Each match carries the reasons it passed
and the things the form cannot check. Open programs are ranked by
typical_amount * approval_prior / effort_hours; closed ones are listed separately.
"""

import datetime
import re

from .data import (AGE_BANDS, DATA_CURRENT_AS_OF, EXPENSES, FSA_REGION, FSA_TABLE, GRANTS,
                   MUNICIPALITIES, ORG_TYPES, OWNERSHIP, PREMISES, REVENUE_BANDS, SECTORS,
                   STATUS_TEXT)

FSA_PATTERN = re.compile(r"^[KLMNP]\d[A-Z]$")
REVENUE_ORDER = list(REVENUE_BANDS.keys())


def derive_region(fsa):
    return FSA_REGION.get(fsa[0], "Ontario")


BIG_CITIES = {"toronto", "ottawa", "mississauga", "brampton", "hamilton", "london", "markham", "vaughan",
              "kitchener", "windsor", "richmond_hill", "oakville", "burlington", "oshawa"}


def derive_municipality(fsa):
    entry = FSA_TABLE.get(fsa)
    return (entry[1] or "other") if entry else "other"


def derive_community(fsa):
    entry = FSA_TABLE.get(fsa)
    return entry[0] if entry else "Ontario"


def is_rural(fsa):
    return fsa[1] == "0"


def evaluate(grant, a):
    r = grant["rules"]
    why = []
    years = datetime.date.today().year - a["year_started"]
    region = derive_region(a["fsa"])
    ownership = set(a["ownership"])
    expenses = set(a["expenses"])

    if "org_types" in r:
        if a["org_type"] not in r["org_types"]:
            return None
        why.append(f"it is open to a {ORG_TYPES[a['org_type']].lower()}")
    if "municipalities" in r:
        if a["municipality"] not in r["municipalities"]:
            return None
        why.append(f"the business is in {MUNICIPALITIES[a['municipality']]}")
    if "not_municipalities" in r and a["municipality"] in r["not_municipalities"]:
        return None
    if r.get("rural_only"):
        if not is_rural(a["fsa"]):
            return None
        why.append("the business is in a rural area")
    if r.get("rural_or_small_town"):
        if not is_rural(a["fsa"]) and a["municipality"] in BIG_CITIES:
            return None
        why.append("the business is outside the large urban centres")
    if r.get("southern_ontario"):
        if region == "Northern Ontario":
            return None
        why.append("the business is in southern Ontario")
    if "regions" in r:
        if region not in r["regions"]:
            return None
        why.append(f"the business is in {region}")
    if "fte_max" in r:
        if a["fte"] > r["fte_max"]:
            return None
        why.append(f"{a['fte']} staff is within the limit of {r['fte_max']}")
    if "fte_min" in r:
        if a["fte"] < r["fte_min"]:
            return None
        why.append(f"the business has at least {r['fte_min']} staff")
    if "years_operating_max" in r:
        if years > r["years_operating_max"]:
            return None
        why.append("the business is newly established" if r["years_operating_max"] == 0 else f"it has operated for {years} year(s), within the limit")
    if "years_operating_min" in r:
        if years < r["years_operating_min"]:
            return None
        why.append(f"it has operated for {years} year(s)")
    if "sectors" in r:
        if a["sector"] not in r["sectors"]:
            return None
        why.append(f"it covers {SECTORS[a['sector']].lower()}")
    if "ownership_any" in r:
        hits = ownership & set(r["ownership_any"])
        if not hits:
            return None
        why.append("the business is " + " and ".join(OWNERSHIP[h].lower() for h in sorted(hits)))
    if "age_bands" in r:
        if a["owner_age"] not in r["age_bands"]:
            return None
        why.append(f"the owner's age ({AGE_BANDS[a['owner_age']].lower()}) qualifies")
    if r.get("student_required"):
        if not a["student"]:
            return None
        why.append("the owner is a student")
    if r.get("not_student") and a["student"]:
        return None
    if "expense_any" in r:
        hits = expenses & set(r["expense_any"])
        if not hits:
            return None
        why.append("funds would go towards " + ", ".join(EXPENSES[h].lower() for h in sorted(hits)))
    if "premises_exclude" in r and a["premises"] in r["premises_exclude"]:
        return None
    if "premises_only" in r:
        if a["premises"] not in r["premises_only"]:
            return None
        why.append("the business has street-level premises")
    if r.get("owns_building"):
        if not a["owns_building"]:
            return None
        why.append("the applicant owns the building")
    if "revenue_max_band" in r and REVENUE_ORDER.index(a["revenue_band"]) > REVENUE_ORDER.index(r["revenue_max_band"]):
        return None
    if "revenue_min_band" in r:
        if REVENUE_ORDER.index(a["revenue_band"]) < REVENUE_ORDER.index(r["revenue_min_band"]):
            return None
        why.append("revenue meets the minimum")
    return why


def ev_score(g):
    return g["typical_amount"] * g["approval_prior"] / max(g["effort_hours"], 1)


def match_grants(a):
    open_matches, closed_matches = [], []
    for g in GRANTS:
        why = evaluate(g, a)
        if why is None:
            continue
        item = {
            "name": g["name"], "body": g["body"], "instrument": g["instrument"],
            "how_you_get_it": g["how_you_get_it"], "amount_text": g["amount_text"],
            "effort_hours": g["effort_hours"], "url": g["url"], "why": why,
            "check_first": g["check_first"], "status": g["status"],
            "status_text": STATUS_TEXT[g["status"]], "last_verified": g["last_verified"],
            "is_loan": "loan" in g["instrument"].lower() and "grant" not in g["instrument"].lower(),
            "is_private": g["level"] == "Private lender",
            "is_equity": "equity" in g["instrument"].lower(),
            "score": round(ev_score(g), 1),
            "id": g["id"], "level": g["level"],
        }
        (closed_matches if g["status"] == "closed" else open_matches).append(item)
    # Grants, credits and rebates first, then public loans, then private loans; by score within each.
    open_matches.sort(key=lambda m: ((2 if m["is_private"] else 1 if m["is_loan"] else 0), -m["score"]))
    days_old = (datetime.date.today() - datetime.date.fromisoformat(DATA_CURRENT_AS_OF)).days
    return {"open": open_matches, "closed": closed_matches, "checked": len(GRANTS),
            "days_since_review": days_old,
            "region": derive_region(a["fsa"]), "municipality": MUNICIPALITIES[a["municipality"]], "community": derive_community(a["fsa"]),
            "rural": is_rural(a["fsa"]),
            "fsa": a["fsa"], "data_current_as_of": DATA_CURRENT_AS_OF}


def parse_answers(p):
    errors = []          # (field id, message) so the form can highlight the right box
    fsa = str(p.get("fsa", "")).upper().strip()
    if not FSA_PATTERN.match(fsa):
        errors.append(("fsa", "Enter the first three characters of an Ontario postal code, for example M5V or K1A."))
    elif fsa not in FSA_TABLE:
        errors.append(("fsa", f"{fsa} is not an assigned Ontario postal code area. Check the first three characters."))
    try:
        year = int(p.get("year_started"))
        if not 1800 <= year <= datetime.date.today().year:
            errors.append(("year_started", "The year the business started must be between 1800 and the current year."))
    except (TypeError, ValueError):
        year = None; errors.append(("year_started", "Enter the year the business started."))
    try:
        fte = int(p.get("fte"))
        if fte < 1:
            errors.append(("fte", "The business must have at least one person working in it, counting the owner."))
    except (TypeError, ValueError):
        fte = None; errors.append(("fte", "Enter the number of people working in the business."))
    for key, vocab, label in [("org_type", ORG_TYPES, "how the business is set up"),
                              ("sector", SECTORS, "what the business does"),
                              ("premises", PREMISES, "where you serve customers"),
                              ("revenue_band", REVENUE_BANDS, "your revenue range"),
                              ("owner_age", AGE_BANDS, "the owner's age range")]:
        if p.get(key) not in vocab:
            errors.append((key, f"Choose {label}."))
    if errors:
        return None, errors
    return {
        "org_type": p["org_type"], "fsa": fsa, "municipality": derive_municipality(fsa), "year_started": year, "fte": fte,
        "sector": p["sector"], "premises": p["premises"], "revenue_band": p["revenue_band"],
        "owner_age": p["owner_age"], "student": bool(p.get("student")),
        "owns_building": bool(p.get("owns_building")),
        "ownership": [o for o in p.get("ownership", []) if o in OWNERSHIP],
        "expenses": [e for e in p.get("expenses", []) if e in EXPENSES],
    }, []


def group_of(item):
    """Which results section a match belongs in, mirroring the sort order above."""
    if item["is_private"]:
        return "private_loan"
    if item["is_loan"]:
        return "public_loan"
    return "grant"


def run_assessment(payload):
    """Validate a raw form payload and return either {"errors": [...]} or the match result."""
    answers, errors = parse_answers(payload or {})
    if errors:
        return {"errors": [{"field": f, "message": m} for f, m in errors]}
    result = match_grants(answers)
    for item in result["open"] + result["closed"]:
        item["group"] = group_of(item)
    return result


def lookup_fsa(code):
    """Describe a postal-code prefix for live feedback on the form."""
    fsa = str(code or "").upper().strip()
    if not FSA_PATTERN.match(fsa):
        return {"fsa": fsa, "valid": False,
                "message": "Enter the first three characters of an Ontario postal code, for example M5V or K1A."}
    if fsa not in FSA_TABLE:
        return {"fsa": fsa, "valid": False,
                "message": f"{fsa} is not an assigned Ontario postal code area. Check the first three characters."}
    return {"fsa": fsa, "valid": True, "community": derive_community(fsa), "region": derive_region(fsa),
            "municipality": MUNICIPALITIES[derive_municipality(fsa)], "rural": is_rural(fsa)}
