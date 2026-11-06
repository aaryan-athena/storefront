"""Storefront web platform.

Serves the eligibility questionnaire, the results view and the methodology page, and exposes
the Python matching engine as a small JSON API. Answers are evaluated in memory and never stored.

Run locally:  python app.py   (then open http://127.0.0.1:5000)
"""

import datetime
import os

from flask import Flask, abort, jsonify, render_template, request

import engine
from engine.catalogue import KINDS, LEVELS, catalogue, site_stats

app = Flask(__name__)
app.json.sort_keys = False

LIST_FIELDS = ("ownership", "expenses")

# Shape of each form question, so the templates are generated from the engine's vocabularies.
FORM = {
    "org_types": engine.ORG_TYPES,
    "sectors": engine.SECTORS,
    "premises": engine.PREMISES,
    "revenue_bands": engine.REVENUE_BANDS,
    "age_bands": engine.AGE_BANDS,
    "ownership": engine.OWNERSHIP,
    "expenses": engine.EXPENSES,
}


def page_context(active=""):
    return {
        "active": active,
        "stats": site_stats(),
        "form": FORM,
        "program_count": len(engine.GRANTS),
        "data_current_as_of": engine.DATA_CURRENT_AS_OF,
        "current_year": datetime.date.today().year,
    }


@app.after_request
def no_store_for_api(resp):
    # Results contain the applicant's answers; keep them out of shared caches.
    if request.path.startswith("/api/"):
        resp.headers["Cache-Control"] = "no-store"
    resp.headers.setdefault("X-Content-Type-Options", "nosniff")
    resp.headers.setdefault("Referrer-Policy", "strict-origin-when-cross-origin")
    return resp


@app.get("/")
def landing():
    return render_template("landing.html", **page_context("home"))


@app.get("/assess")
def assess():
    return render_template("assess.html", **page_context("assess"))


@app.get("/programs")
def programs():
    return render_template("programs.html", programs=catalogue(), levels=LEVELS, kinds=KINDS,
                           **page_context("programs"))


@app.get("/methodology")
def methodology():
    return render_template("methodology.html", standalone=True, **page_context("methodology"))


@app.errorhandler(404)
def not_found(err):
    if request.path.startswith("/api/"):
        return jsonify({"error": "Not found"}), 404
    return render_template("404.html", **page_context()), 404


@app.post("/api/match")
def api_match():
    payload = request.get_json(silent=True)
    if not isinstance(payload, dict):
        abort(400, description="Expected a JSON object.")
    for key in LIST_FIELDS:
        if not isinstance(payload.get(key, []), list):
            payload[key] = []
    result = engine.run_assessment(payload)
    return jsonify(result), (422 if "errors" in result else 200)


@app.get("/api/fsa/<code>")
def api_fsa(code):
    return jsonify(engine.lookup_fsa(code[:3]))


@app.get("/api/programs")
def api_programs():
    """Public catalogue of programs (rules included) for transparency and reuse."""
    keep = ("id", "name", "body", "level", "instrument", "how_you_get_it", "amount_text", "url",
            "rules", "check_first", "status", "last_verified")
    return jsonify({"data_current_as_of": engine.DATA_CURRENT_AS_OF,
                    "programs": [{k: g[k] for k in keep} for g in engine.GRANTS]})


@app.get("/healthz")
def healthz():
    return {"ok": True, "programs": len(engine.GRANTS)}


@app.errorhandler(400)
def bad_request(err):
    return jsonify({"error": getattr(err, "description", "Bad request")}), 400


if __name__ == "__main__":
    app.run(host="127.0.0.1", port=int(os.environ.get("PORT", 5000)),
            debug=os.environ.get("FLASK_DEBUG") == "1")
