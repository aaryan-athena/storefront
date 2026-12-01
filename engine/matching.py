"""Storefront Stage 1: grant matching.

Every rule must pass for a program to match. Each match carries the reasons it passed and the things
the form cannot check. Open programs are ranked by typical_amount * approval_prior / effort_hours;
closed ones are listed separately. Ported from the notebook (storefront_new.py), with the program
list passed in so it can come from Firestore.
"""

import re

from .clock import fmt_moment, live_status, now_ontario
from .data import (AGE_BANDS, EXPENSES, FSA_REGION, FSA_TABLE, MUNICIPALITIES, ORG_TYPES, OWNERSHIP,
                   PLACES, PREMISES, REVENUE_BANDS, SECTORS)

FSA_PATTERN = re.compile(r"^[KLMNP]\d[A-Z]$")
REVENUE_ORDER = list(REVENUE_BANDS.keys())
BIG_CITIES = {"toronto", "ottawa", "mississauga", "brampton", "hamilton", "london", "markham", "vaughan",
              "kitchener", "windsor", "richmond_hill", "oakville", "burlington", "oshawa"}


def derive_region(fsa):
    return FSA_REGION.get(fsa[0], "Ontario")


def derive_municipality(fsa):
    entry = FSA_TABLE.get(fsa)
    return (entry[1] or "other") if entry else "other"


def derive_community(fsa):
    entry = FSA_TABLE.get(fsa)
    return entry[0] if entry else "Ontario"


def is_rural(fsa):
    return fsa[1] == "0"


def place_match(keys, fsa):
    """(place name, True) if the FSA lies inside one of the places, (name, False) if it is a shared
    rural FSA that covers part of one, or None."""
    partial = None
    for k in keys:
        p = PLACES.get(k)
        if not p:
            continue
        if fsa in p["fsas"]:
            return p["name"], True
        if partial is None and fsa in p["shared_fsas"]:
            partial = (p["name"], False)
    return partial


def local_coverage(grants):
    """Municipalities and FSAs that have at least one local program; the generic 'your municipality'
    entry (rule no_local_programs) is shown only elsewhere."""
    munis = {m for g in grants for m in g["rules"].get("municipalities", []) if m != "other"}
    fsas = {f for g in grants for k in g["rules"].get("places", [])
            if k in PLACES and not PLACES[k].get("regional") for f in PLACES[k]["fsas"]}
    return munis, fsas


def evaluate(grant, a, local_munis, local_fsas, year):
    r = grant["rules"]
    why = []
    years = year - a["year_started"]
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
    if "places" in r:
        hit = place_match(r["places"], a["fsa"])
        if hit is None:
            return None
        why.append(f"the business is in {hit[0]}" if hit[1] else f"the postal area {a['fsa']} includes part of {hit[0]}")
    if r.get("no_local_programs") and (a["municipality"] in local_munis or a["fsa"] in local_fsas):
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
        why.append("the business is newly established" if r["years_operating_max"] == 0
                   else f"it has operated for {years} year(s), within the limit")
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


def place_caveat(g, a):
    keys = g["rules"].get("places")
    if not keys:
        return []
    hit = place_match(keys, a["fsa"])
    if hit and not hit[1]:
        return [f"The postal area {a['fsa']} covers more than one municipality. This program applies only to "
                f"businesses located in {hit[0]}; confirm that the address is inside it before applying."]
    return []


def ev_score(g):
    return g["typical_amount"] * g["approval_prior"] / max(g["effort_hours"], 1)


def kind_flags(g):
    ins = g["instrument"].lower()
    return {
        "is_loan": "loan" in ins and "grant" not in ins,
        "is_private": g["level"] == "Private lender",
        "is_equity": "equity" in ins,
        "is_contest": g["level"] == "Private" and any(w in ins for w in ("contest", "competition", "award")),
    }


def group_of(item):
    if item["is_private"]:
        return "private_loan"
    if item["is_loan"]:
        return "public_loan"
    if item["is_contest"]:
        return "contest"
    return "grant"


_GROUP_RANK = {"grant": 0, "contest": 1, "public_loan": 2, "private_loan": 3}


def match_grants(a, grants, dates_by_id, now=None):
    """Match answers `a` against `grants` (active programs only), using saved intake `dates_by_id`."""
    now = now or now_ontario()
    local_munis, local_fsas = local_coverage(grants)
    open_matches, closed_matches = [], []
    for g in grants:
        why = evaluate(g, a, local_munis, local_fsas, now.year)
        if why is None:
            continue
        status, status_text = live_status(g, dates_by_id.get(g["id"]), now)
        item = {
            "id": g["id"], "name": g["name"], "body": g["body"], "instrument": g["instrument"],
            "how_you_get_it": g["how_you_get_it"], "amount_text": g["amount_text"],
            "typical_amount": g["typical_amount"], "effort_hours": g["effort_hours"], "url": g["url"],
            "why": why, "check_first": list(g["check_first"]) + place_caveat(g, a), "status": status,
            "status_text": status_text, "typical_source": g.get("typical_source") or "placeholder",
            "score": round(ev_score(g), 1), **kind_flags(g),
        }
        item["group"] = group_of(item)
        (closed_matches if status == "closed" else open_matches).append(item)
    # Grants, credits and rebates first, then contests, then public loans, then private loans.
    open_matches.sort(key=lambda m: (_GROUP_RANK[m["group"]], -m["score"]))
    return {"open": open_matches, "closed": closed_matches, "checked": len(grants),
            "region": derive_region(a["fsa"]), "municipality": MUNICIPALITIES[a["municipality"]],
            "community": derive_community(a["fsa"]), "rural": is_rural(a["fsa"]),
            "fsa": a["fsa"], "checked_at": fmt_moment(now)}


def parse_answers(p, now=None):
    year_now = (now or now_ontario()).year
    errors = []  # (field id, message) so the form can highlight the right box
    fsa = str(p.get("fsa", "")).upper().strip()
    if not FSA_PATTERN.match(fsa):
        errors.append(("fsa", "Enter the first three characters of an Ontario postal code, for example M5V or K1A."))
    elif fsa not in FSA_TABLE:
        errors.append(("fsa", f"{fsa} is not an assigned Ontario postal code area. Check the first three characters."))
    try:
        year = int(p.get("year_started"))
        if not 1800 <= year <= year_now:
            errors.append(("year_started", "The year the business started must be between 1800 and the current year."))
    except (TypeError, ValueError):
        year = None
        errors.append(("year_started", "Enter the year the business started."))
    try:
        fte = int(p.get("fte"))
        if fte < 1:
            errors.append(("fte", "The business must have at least one person working in it, counting the owner."))
    except (TypeError, ValueError):
        fte = None
        errors.append(("fte", "Enter the number of people working in the business."))
    for key, vocab, label in [("org_type", ORG_TYPES, "how the business is set up"),
                              ("sector", SECTORS, "what the business does"),
                              ("premises", PREMISES, "where you serve customers"),
                              ("revenue_band", REVENUE_BANDS, "your revenue range"),
                              ("owner_age", AGE_BANDS, "the owner's age range")]:
        if p.get(key) not in vocab:
            errors.append((key, f"Choose {label}."))
    if errors:
        return None, errors
    lists = {k: p.get(k) if isinstance(p.get(k), list) else [] for k in ("ownership", "expenses")}
    return {
        "org_type": p["org_type"], "fsa": fsa, "municipality": derive_municipality(fsa), "year_started": year,
        "fte": fte, "sector": p["sector"], "premises": p["premises"], "revenue_band": p["revenue_band"],
        "owner_age": p["owner_age"], "student": bool(p.get("student")),
        "owns_building": bool(p.get("owns_building")),
        "ownership": [o for o in lists["ownership"] if o in OWNERSHIP],
        "expenses": [e for e in lists["expenses"] if e in EXPENSES],
    }, []


def run_assessment(payload, grants, dates_by_id, now=None):
    """Validate a raw form payload and return either {"errors": [...]} or the match result."""
    answers, errors = parse_answers(payload or {}, now)
    if errors:
        return {"errors": [{"field": f, "message": m} for f, m in errors]}
    return match_grants(answers, grants, dates_by_id, now)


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
