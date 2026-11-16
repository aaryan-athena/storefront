import datetime

import pytest

import engine
from app import app

BASE = {
    "org_type": "corporation", "sector": "retail", "fsa": "P3A", "year_started": 2021, "fte": 4,
    "revenue_band": "100k_500k", "premises": "storefront", "owns_building": False,
    "owner_age": "30_39", "student": False, "ownership": [], "expenses": ["equipment", "marketing", "renovation"],
}


@pytest.fixture
def client():
    app.config["TESTING"] = True
    return app.test_client()


def test_pages_render(client):
    for path in ("/", "/assess", "/programs", "/methodology", "/healthz"):
        assert client.get(path).status_code == 200, path
    assert str(len(engine.GRANTS)).encode() in client.get("/").data
    assert client.get("/nope").status_code == 404
    assert client.get("/api/nope").get_json() == {"error": "Not found"}


def test_catalogue_lists_every_program(client):
    html = client.get("/programs").data.decode()
    assert html.count('class="cat-card"') == len(engine.GRANTS)
    from engine.catalogue import catalogue, site_stats
    s = site_stats()
    assert s["municipal"] + s["provincial"] + s["federal"] + s["other"] == len(engine.GRANTS)
    assert all(p["eligibility"] for p in catalogue() if engine.GRANTS)


def test_fsa_lookup(client):
    d = client.get("/api/fsa/p3a").get_json()
    assert d["valid"] and d["community"] == "Greater Sudbury" and d["region"] == "Northern Ontario"
    assert client.get("/api/fsa/X1A").get_json()["valid"] is False
    assert client.get("/api/fsa/K1D").get_json()["valid"] is False  # unassigned


def test_match_matches_design_example(client):
    r = client.post("/api/match", json=BASE)
    assert r.status_code == 200
    d = r.get_json()
    names = [m["name"] for m in d["open"]]
    assert any(n.startswith("Rural Ontario Development Program - Business") for n in names)
    assert {m["group"] for m in d["open"]} <= {"grant", "public_loan", "private_loan"}
    # Grants come before public loans, which come before private loans.
    order = {"grant": 0, "public_loan": 1, "private_loan": 2}
    ranks = [order[m["group"]] for m in d["open"]]
    assert ranks == sorted(ranks)


def test_validation_errors(client):
    r = client.post("/api/match", json={**BASE, "fsa": "ZZZ", "fte": 0, "revenue_band": ""})
    assert r.status_code == 422
    fields = {e["field"] for e in r.get_json()["errors"]}
    assert fields == {"fsa", "fte", "revenue_band"}


def test_bad_payloads(client):
    assert client.post("/api/match", data="nope", content_type="application/json").status_code == 400
    r = client.post("/api/match", json={**BASE, "expenses": "rd"})  # not a list -> treated as none
    assert r.status_code == 200


def test_future_year_rejected():
    res = engine.run_assessment({**BASE, "year_started": datetime.date.today().year + 1})
    assert res["errors"][0]["field"] == "year_started"


# ---------------------------------------------------------------- Part 2: allocator

import app as app_module  # noqa: E402

RETAIL_SPEND = {"payroll": 17000, "compliance": 3000, "overhead": 17000, "direct": 62000, "discretionary": 1000}


def allocate(client, **body):
    payload = {"grants": [{"amount": "10,000"}], "sector": "retail", "employees": "4", **body}
    return client.post("/api/allocate", json=payload)


def test_new_pages_render(client):
    for path in ("/allocate", "/privacy", "/signin", "/signup", "/reset", "/auth/action", "/dashboard", "/account"):
        assert client.get(path).status_code == 200, path
    assert client.get("/login").status_code == 301


def test_pages_render_with_auth_enabled(client, monkeypatch):
    monkeypatch.setattr(app_module, "AUTH_ENABLED", True)
    monkeypatch.setattr(app_module, "FIREBASE_WEB", {**app_module.FIREBASE_WEB, "apiKey": "k", "projectId": "p"})
    for path in ("/", "/allocate", "/privacy", "/signin", "/signup", "/reset", "/auth/action", "/dashboard", "/account"):
        html = client.get(path).data.decode()
        assert "js/auth.js" in html, path
    assert 'id="signin-form"' in client.get("/signin").data.decode()
    assert 'id="delete-form"' in client.get("/account").data.decode()


def test_auth_pages_degrade_without_config(client, monkeypatch):
    monkeypatch.setattr(app_module, "AUTH_ENABLED", False)
    html = client.get("/signin").data.decode()
    assert "Accounts are not available yet" in html and "js/auth.js" not in html


def test_allocate_generic_split(client):
    d = allocate(client).get_json()
    assert d["status"] == "ok" and d["generic"] is True
    assert [l["category"] for l in d["lines"]] == ["payroll", "compliance", "overhead", "direct", "discretionary"]
    assert round(sum(l["dollars"] for l in d["lines"]), 2) == 10000
    assert d["lines"][0]["dollars"] == 0  # open-ended money never pays ongoing wages
    assert all(l["firmness"] == "generic" for l in d["lines"])
    assert d["saved_for_learning"] is False


def test_allocate_with_spending(client):
    d = allocate(client, spending=RETAIL_SPEND, from_books=True, revenue_trend="up", profit_status="making").get_json()
    assert d["status"] == "ok" and d["generic"] is False
    assert round(sum(l["dollars"] for l in d["lines"]), 2) == 10000
    assert {l["firmness"] for l in d["lines"]} <= {"firm", "likely", "uncertain"}


def test_allocate_restricted_money_stays_within_its_rules(client):
    grants = [{"amount": 5000, "name": "Wage subsidy", "restricted": True, "allowed": ["payroll"]},
              {"amount": 5000, "name": "Open"}]
    d = allocate(client, grants=grants, spending=RETAIL_SPEND).get_json()
    assert d["status"] == "ok"
    by = {l["category"]: {g["name"]: g["dollars"] for g in l["by_grant"]} for l in d["lines"]}
    assert by["payroll"] == {"Wage subsidy": 5000}
    assert all("Wage subsidy" not in v for k, v in by.items() if k != "payroll")


def test_allocate_asks_to_confirm_unusual_figures_then_accepts_them(client):
    spend = {**RETAIL_SPEND, "compliance": 0}  # near-zero compliance always asks
    d = allocate(client, spending=spend).get_json()
    assert d["status"] == "confirm"
    flagged = [f["category"] for f in d["flags"]]
    assert "compliance" in flagged
    assert "lapsed insurance" in next(f["message"] for f in d["flags"] if f["category"] == "compliance")
    d2 = allocate(client, spending=spend, deliberate=flagged).get_json()
    assert d2["status"] == "ok" and d2["deliberate"] == sorted(flagged)


def test_allocate_rejects_impossible_figures(client):
    spend = {"payroll": 0, "compliance": 0, "overhead": 0, "direct": 0, "discretionary": 100000}
    d = allocate(client, spending=spend).get_json()
    assert d["status"] == "rejected" and d["reasons"]


def test_allocate_validation(client):
    r = allocate(client, grants=[{"amount": ""}, {"amount": 50, "restricted": True, "allowed": []}],
                 sector="nope", employees="0", spending={"payroll": "-5"})
    assert r.status_code == 422
    fields = {e["field"] for e in r.get_json()["errors"]}
    assert fields == {"amount-0", "allowed-1", "sector", "employees", "spend-payroll"}
    assert client.post("/api/allocate", data="x", content_type="application/json").status_code == 400


def test_allocate_fallback_sector_and_learning_is_off_without_service_account(client):
    d = allocate(client, sector="tech", learn=True, spending=RETAIL_SPEND,
                 revenue_trend="up", profit_status="making").get_json()
    assert d["status"] in ("ok", "confirm")
    assert client.delete("/api/me/record").status_code == 204


def test_learning_moves_target_once_enough_businesses_do_well():
    from engine.allocator import Record, industry_average, learn_target
    t0 = industry_average("retail")
    shares = (0.25, 0.05, 0.20, 0.45, 0.05)
    recs = [Record("retail", 3, shares, "up", "making") for _ in range(40)]
    belief = learn_target("retail", 3, recs)
    assert belief.active and belief.mean != tuple(t0)
    assert not learn_target("retail", 3, recs[:10]).active
