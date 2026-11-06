"""Presentation helpers over the program data: categories, readable rule summaries and site stats."""

from collections import Counter

from .data import (AGE_BANDS, EXPENSES, GRANTS, MUNICIPALITIES, ORG_TYPES, OWNERSHIP, PREMISES,
                   REVENUE_BANDS, SECTORS, STATUS_TEXT)

LEVELS = {"municipal": "Municipal", "provincial": "Provincial", "federal": "Federal",
          "other": "Non-profit & private"}
KINDS = {"grant": "Grants & support", "credit": "Tax credits", "loan": "Public loans",
         "private": "Private loans", "equity": "Equity"}


def level_of(g):
    lv = g["level"]
    if lv.startswith(("City of", "Ottawa")) or lv == "Municipal":
        return "municipal"
    if lv.startswith("Provincial"):
        return "provincial"
    if lv.startswith("Federal") or lv == "Rural Ontario":
        return "federal"
    return "other"


def kind_of(g):
    ins = g["instrument"].lower()
    if g["level"] == "Private lender":
        return "private"
    if "equity" in ins:
        return "equity"
    if "loan" in ins and "grant" not in ins:
        return "loan"
    if "tax credit" in ins:
        return "credit"
    return "grant"


def _join(keys, vocab):
    names = [vocab[k] for k in keys if k in vocab]
    if len(names) <= 3:
        return ", ".join(n.lower() if i else n for i, n in enumerate(names))
    return ", ".join(names[:3]) + f" and {len(names) - 3} more"


def rules_summary(r):
    """Turn a program's rule dict into short, human-readable eligibility lines."""
    out = []
    if "municipalities" in r:
        out.append("Located in " + " or ".join(MUNICIPALITIES[m] for m in r["municipalities"]))
    if "not_municipalities" in r:
        out.append("Outside " + ", ".join(MUNICIPALITIES[m] for m in r["not_municipalities"]))
    if "regions" in r:
        out.append("Located in " + " or ".join(r["regions"]))
    if r.get("southern_ontario"):
        out.append("Located in southern Ontario")
    if r.get("rural_or_small_town"):
        out.append("Rural area or smaller community")
    if r.get("rural_only"):
        out.append("Rural area only")
    if "org_types" in r:
        out.append("Open to: " + _join(r["org_types"], ORG_TYPES))
    if "sectors" in r:
        out.append("Sectors: " + _join(r["sectors"], SECTORS))
    if "ownership_any" in r:
        out.append(" or ".join(OWNERSHIP[o] for o in r["ownership_any"]))
    if "age_bands" in r:
        out.append("Owner aged " + " or ".join(AGE_BANDS[a].lower() for a in r["age_bands"]))
    if r.get("student_required"):
        out.append("Owner is a returning student")
    if "fte_min" in r and "fte_max" in r:
        out.append(f"{r['fte_min']} to {r['fte_max']} staff")
    elif "fte_min" in r:
        out.append(f"At least {r['fte_min']} staff")
    elif "fte_max" in r:
        out.append(f"Up to {r['fte_max']} staff")
    if r.get("years_operating_max") == 0:
        out.append("New businesses only")
    elif "years_operating_max" in r:
        out.append(f"Operating {r['years_operating_max']} years or less")
    if "years_operating_min" in r:
        out.append(f"Operating at least {r['years_operating_min']} year{'s' if r['years_operating_min'] > 1 else ''}")
    if "premises_only" in r:
        out.append(" or ".join(PREMISES[p] for p in r["premises_only"]))
    if r.get("owns_building"):
        out.append("Applicant owns the building")
    if "revenue_min_band" in r:
        out.append("Revenue " + REVENUE_BANDS[r["revenue_min_band"]].lower() + " or more")
    if "expense_any" in r:
        out.append("Funds: " + _join(r["expense_any"], EXPENSES))
    return out


def catalogue():
    items = []
    for g in GRANTS:
        items.append({
            "id": g["id"], "name": g["name"], "body": g["body"], "level": level_of(g),
            "level_text": LEVELS[level_of(g)], "kind": kind_of(g), "kind_text": KINDS[kind_of(g)],
            "instrument": g["instrument"], "amount_text": g["amount_text"], "url": g["url"],
            "status": g["status"], "status_text": STATUS_TEXT[g["status"]],
            "eligibility": rules_summary(g["rules"]), "check_first": g["check_first"],
            "effort_hours": g["effort_hours"],
        })
    items.sort(key=lambda i: (list(LEVELS).index(i["level"]), i["name"].lower()))
    return items


def site_stats():
    levels = Counter(level_of(g) for g in GRANTS)
    kinds = Counter(kind_of(g) for g in GRANTS)
    return {
        "programs": len(GRANTS),
        "municipal": levels["municipal"], "provincial": levels["provincial"],
        "federal": levels["federal"], "other": levels["other"],
        "non_repayable": kinds["grant"] + kinds["credit"],
        "open_now": sum(1 for g in GRANTS if g["status"] in ("open", "rolling", "filing")),
        "sectors": len(SECTORS),
    }
