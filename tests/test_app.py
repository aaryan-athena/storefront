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
