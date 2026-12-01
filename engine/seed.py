"""Build the documents the admin panel's seed button writes to Firestore."""

import copy

from .clock import windows_from_pairs
from .data import GRANTS, PROGRAM_DATES

# Fields every stored program document carries, in display order.
EDITABLE_FIELDS = ("name", "body", "level", "instrument", "how_you_get_it", "amount_text", "typical_amount",
                   "typical_source", "url", "status", "effort_hours", "approval_prior", "prior_source",
                   "check_first", "rules", "dates", "allowed_buckets", "active")


def dates_for(grant_id):
    saved = PROGRAM_DATES.get(grant_id) or {}
    out = {}
    if saved.get("windows"):
        out["windows"] = windows_from_pairs(saved["windows"])
    if saved.get("deadlines"):
        out["deadlines"] = list(saved["deadlines"])
    return out


def seed_documents():
    """One document per bundled program, keyed by program id."""
    docs = {}
    for g in GRANTS:
        d = copy.deepcopy(g)
        d.setdefault("typical_source", None)
        d["dates"] = dates_for(g["id"])
        d["allowed_buckets"] = None   # Stage 2: None = the grant may pay for any bucket
        d["active"] = True
        docs[g["id"]] = d
    return docs
