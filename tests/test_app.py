import datetime

import pytest

from app import create_app
from engine import clock
from engine.clock import ONTARIO_TZ
from engine.data import FSA_TABLE, GRANTS, PLACES, PROGRAM_DATES
from engine.seed import seed_documents
from engine.stage2 import STAGE2_SECTORS
from engine.validation import validate_grant
from services.auth import safe_next
from services.config import Settings
from services.repository import GrantStore, MemoryBackend
from services.userdata import MemoryUserBackend, UserData

ADMIN = "admin@example.com"
BASE = {
    "org_type": "corporation", "sector": "retail", "fsa": "P3A", "year_started": 2021, "fte": 4,
    "revenue_band": "100k_500k", "premises": "storefront", "owns_building": False,
    "owner_age": "30_39", "student": False, "ownership": [], "expenses": ["equipment", "marketing", "renovation"],
}


@pytest.fixture
def app():
    settings = Settings(dev_fake_auth=True, admin_emails=frozenset({ADMIN}), cache_seconds=0, secret_key="test")
    a = create_app(settings, GrantStore(MemoryBackend(), cache_seconds=0), UserData(MemoryUserBackend()))
    a.config["TESTING"] = True
    return a


@pytest.fixture
def client(app):
    return app.test_client()


def login(client, email="owner@example.com"):
    r = client.post("/auth/session", json={"devEmail": email})
    assert r.status_code == 200, r.get_json()


@pytest.fixture
def fixed_now():
    clock._NOW_OVERRIDE = datetime.datetime(2027, 1, 20, 12, 0, tzinfo=ONTARIO_TZ)
    yield clock._NOW_OVERRIDE
    clock._NOW_OVERRIDE = None


# ---------------- data ----------------
def test_bundled_data_is_valid():
    docs = seed_documents()
    assert len(docs) == len(GRANTS) == 365
    assert {k: e for k, d in docs.items() if (e := validate_grant(d))} == {}
    ids = {g["id"] for g in GRANTS}
    assert set(PROGRAM_DATES) <= ids
    for p in PLACES.values():
        assert set(p["fsas"] + p["shared_fsas"]) <= set(FSA_TABLE)


def test_stage2_offers_exactly_six_industries():
    assert list(STAGE2_SECTORS.values()) == [
        "Professional (Business) Services", "Professional/Personal Services", "Tourism/accommodations/travel",
        "Shop/Retail", "Restaurant/food service", "Other"]


# ---------------- access control ----------------
def test_public_pages(client):
    for path in ("/", "/methodology", "/login", "/healthz"):
        assert client.get(path).status_code == 200, path
    assert client.get("/nope").status_code == 404


def test_modules_require_sign_in(client):
    for path in ("/assess", "/allocate", "/programs", "/admin"):
        r = client.get(path)
        assert r.status_code == 302 and "/login?next=" in r.headers["Location"], path
    assert client.post("/api/match", json=BASE).status_code == 401
    assert client.post("/api/allocate", json={}).status_code == 401
    assert client.get("/api/fsa/P3A").status_code == 401
    assert client.get("/api/admin/grants").status_code == 401


def test_signed_in_user_but_not_admin(client):
    login(client)
    for path in ("/assess", "/allocate", "/programs"):
        assert client.get(path).status_code == 200, path
    assert client.get("/admin").status_code == 302
    assert client.get("/api/admin/grants").status_code == 403
    assert client.post("/api/admin/seed", json={}).status_code == 403


def test_logout_clears_session(client):
    login(client)
    client.post("/auth/logout")
    assert client.get("/assess").status_code == 302


def test_dev_auth_refuses_remote_and_forwarded_requests(app):
    remote = app.test_client()
    r = remote.post("/auth/session", json={"devEmail": "x@example.com"}, environ_base={"REMOTE_ADDR": "10.0.0.5"})
    assert r.status_code == 401
    r = app.test_client().post("/auth/session", json={"devEmail": "x@example.com"},
                               headers={"X-Forwarded-For": "127.0.0.1"}, environ_base={"REMOTE_ADDR": "10.0.0.5"})
    assert r.status_code == 401


def test_cross_site_session_post_refused(client):
    r = client.post("/auth/session", json={"devEmail": "x@example.com"}, headers={"Origin": "https://evil.example"})
    assert r.status_code == 403


def test_safe_next():
    assert safe_next("//evil.com") == "/assess"
    assert safe_next("https://evil.com") == "/assess"
    assert safe_next("/allocate") == "/allocate"


# ---------------- Stage 1 ----------------
def test_match_on_bundled_data(client):
    login(client)
    d = client.post("/api/match", json=BASE).get_json()
    assert d["checked"] == 365
    names = [m["name"] for m in d["open"] + d["closed"]]
    assert any(n.startswith("Rural Ontario Development Program - Business") for n in names)
    ranks = [{"grant": 0, "contest": 1, "public_loan": 2, "private_loan": 3}[m["group"]] for m in d["open"]]
    assert ranks == sorted(ranks)
    assert all("typical_amount" in m and "id" in m for m in d["open"])


def test_validation_errors(client):
    login(client)
    r = client.post("/api/match", json={**BASE, "fsa": "ZZZ", "fte": 0, "revenue_band": ""})
    assert r.status_code == 422
    assert {e["field"] for e in r.get_json()["errors"]} == {"fsa", "fte", "revenue_band"}


def test_fsa_lookup(client):
    login(client)
    d = client.get("/api/fsa/p3a").get_json()
    assert d["valid"] and d["community"] == "Greater Sudbury"


def test_live_status_from_intake_windows(fixed_now):
    g = next(g for g in GRANTS if g["id"] == "on_eodf")
    status, text = clock.live_status(g, seed_documents()["on_eodf"]["dates"], fixed_now)
    assert status == "open" and "January 21, 2027" in text
    status, text = clock.live_status(g, seed_documents()["on_eodf"]["dates"],
                                     datetime.datetime(2027, 2, 1, tzinfo=ONTARIO_TZ))
    assert status == "closed" and "February 18, 2027" in text


# ---------------- Stage 2 ----------------
SPEND = {"payroll": 40000, "compliance": 500, "overhead": 20000, "direct": 60000, "discretionary": 2000}


def test_allocate_confirm_then_plan(client):
    login(client)
    gid = client.post("/api/match", json=BASE).get_json()["open"][0]["id"]
    body = {"sector": "retail", "employees": 4, "spending": SPEND, "grants": [{"id": gid, "amount": 10000}]}
    d = client.post("/api/allocate", json=body).get_json()
    assert d["kind"] == "confirm" and [f["category"] for f in d["flags"]] == ["compliance"]
    d = client.post("/api/allocate", json={**body, "deliberate": ["compliance"]}).get_json()
    assert d["kind"] == "recommendation"
    assert abs(sum(l["dollars"] for l in d["lines"]) - 10000) < 0.01
    assert d["lines"][0]["category"] == "payroll" and d["lines"][0]["dollars"] == 0


def test_allocate_generic_and_rejects_non_stage2_sector(client):
    login(client)
    d = client.post("/api/allocate", json={"sector": "other", "employees": 2, "grants": [{"name": "Test", "amount": 5000}]}).get_json()
    assert d["kind"] == "recommendation" and d["generic"]
    r = client.post("/api/allocate", json={"sector": "manufacturing", "employees": 2, "grants": [{"name": "T", "amount": 1}]})
    assert r.status_code == 422 and r.get_json()["errors"][0]["field"] == "sector"


# ---------------- admin ----------------
def test_admin_must_seed_before_editing(client):
    login(client, ADMIN)
    d = client.get("/api/admin/grants").get_json()
    assert d["source"] == "bundled" and not d["writable"] and len(d["grants"]) == 365
    doc = d["grants"][0]
    r = client.put(f"/api/admin/grants/{doc['id']}", json=doc)
    assert r.status_code == 409 and "Seed" in r.get_json()["errors"][0]


def test_admin_seed_edit_hide_delete(client, fixed_now):
    login(client, ADMIN)
    assert client.get("/admin").status_code == 200
    r = client.post("/api/admin/seed", json={}).get_json()
    assert r["written"] == 365
    assert client.post("/api/admin/seed", json={}).get_json()["written"] == 0  # nothing new; edits kept

    grants = {g["id"]: g for g in client.get("/api/admin/grants").get_json()["grants"]}
    rod = grants["rod_business"]
    assert rod["live_status"] == "open"  # Jan 20, 2027 is inside the Jan 18 - Feb 25, 2027 window
    # Move the window so it is closed on the fixed date, and check the matcher follows.
    rod["dates"] = {"windows": [{"opens": "2027-03-01", "closes": "2027-03-31"}]}
    saved = client.put("/api/admin/grants/rod_business", json=rod).get_json()
    assert saved["grant"]["live_status"] == "closed" and "March 1, 2027" in saved["grant"]["live_status_text"]
    m = client.post("/api/match", json=BASE).get_json()
    assert "rod_business" in [x["id"] for x in m["closed"]]

    rod["active"] = False
    client.put("/api/admin/grants/rod_business", json=rod)
    m = client.post("/api/match", json=BASE).get_json()
    assert "rod_business" not in [x["id"] for x in m["open"] + m["closed"]]
    assert m["checked"] == 364

    bad = {**rod, "id": "new_prog", "create": True, "url": "ftp://x", "rules": {"nope": 1}}
    r = client.put("/api/admin/grants/new_prog", json=bad)
    assert r.status_code == 422 and len(r.get_json()["errors"]) >= 2
    dup = {**rod, "create": True}
    assert client.put("/api/admin/grants/rod_business", json=dup).status_code == 409

    assert client.delete("/api/admin/grants/rod_business").status_code == 200
    assert client.delete("/api/admin/grants/rod_business").status_code == 404


def test_admin_rejects_cross_site_writes(client):
    login(client, ADMIN)
    r = client.post("/api/admin/seed", json={}, headers={"Origin": "https://evil.example"})
    assert r.status_code == 403


# ---------------- merged from origin/main: allocator behaviour ----------------
def test_future_year_rejected(client):
    login(client)
    r = client.post("/api/match", json={**BASE, "year_started": datetime.date.today().year + 1})
    assert r.status_code == 422 and r.get_json()["errors"][0]["field"] == "year_started"


def test_allocate_rejects_impossible_figures(client):
    login(client)
    spend = {"payroll": 0, "compliance": 0, "overhead": 0, "direct": 0, "discretionary": 100000}
    d = client.post("/api/allocate", json={"sector": "retail", "employees": 3, "spending": spend,
                                           "grants": [{"name": "X", "amount": 5000}]}).get_json()
    assert d["kind"] == "rejected" and d["reasons"]


def test_confirm_message_uses_friendly_labels(client):
    login(client)
    d = client.post("/api/allocate", json={"sector": "retail", "employees": 4, "spending": {**SPEND, "compliance": 0},
                                           "grants": [{"name": "X", "amount": 5000}]}).get_json()
    f = next(f for f in d["flags"] if f["category"] == "compliance")
    assert f["message"].startswith("Compliance is") and "lapsed insurance" in f["message"]


def test_admin_restricted_grant_stays_within_its_buckets(client):
    login(client, ADMIN)
    client.post("/api/admin/seed", json={})
    g = next(g for g in client.get("/api/admin/grants").get_json()["grants"] if g["id"] == "canada_summer_jobs")
    g["allowed_buckets"] = ["payroll"]
    assert client.put("/api/admin/grants/canada_summer_jobs", json=g).status_code == 200
    d = client.post("/api/allocate", json={"sector": "retail", "employees": 4, "spending": SPEND, "deliberate": ["compliance"],
                                           "grants": [{"id": "canada_summer_jobs", "amount": 5000},
                                                      {"name": "Open money", "amount": 5000}]}).get_json()
    assert d["kind"] == "recommendation"
    name = g["name"]
    by = {l["category"]: l["by_grant"] for l in d["lines"]}
    assert by["payroll"].get(name) == 5000
    assert all(name not in v for k, v in by.items() if k != "payroll")


def test_learning_moves_target_once_enough_businesses_do_well():
    from engine.allocator import Record, industry_average, learn_target
    t0 = industry_average("retail")
    shares = (0.25, 0.05, 0.20, 0.45, 0.05)
    recs = [Record("retail", 3, shares, "up", "making") for _ in range(40)]
    belief = learn_target("retail", 3, recs)
    assert belief.active and belief.mean != tuple(t0)
    assert not learn_target("retail", 3, recs[:10]).active


def test_learning_record_is_opt_in_and_used(app, client):
    login(client)
    body = {"sector": "retail", "employees": 4, "spending": SPEND, "deliberate": ["compliance"],
            "revenue_trend": "up", "profit_status": "making", "grants": [{"name": "X", "amount": 5000}]}
    assert client.post("/api/allocate", json=body).get_json()["saved_for_learning"] is False
    d = client.post("/api/allocate", json={**body, "learn": True}).get_json()
    assert d["saved_for_learning"] is True and not d["learned"]
    users = app.extensions["sf_users"]
    assert len(users.records()) == 1
    # Without both performance answers there is nothing to learn from, even when opted in.
    d = client.post("/api/allocate", json={**body, "learn": True, "profit_status": ""}).get_json()
    assert d["saved_for_learning"] is False
    # Enough businesses doing well: the target is learned.
    for i in range(40):
        users.backend.put_record(f"u{i}", {"sector": "retail", "employees": 3, "shares": [0.25, 0.05, 0.2, 0.45, 0.05],
                                           "revenue_trend": "up", "profit_status": "making"})
    users._records = None
    assert client.post("/api/allocate", json=body).get_json()["learned"] is True
    assert client.delete("/api/me/record").status_code == 204


# ---------------- merged from origin/main: account pages ----------------
def test_account_pages(client):
    assert client.get("/privacy").status_code == 200
    for path in ("/dashboard", "/account"):
        assert client.get(path).status_code == 302
    for old, mode in (("/signup", "mode=signup"), ("/register", "mode=signup"), ("/reset", "mode=reset")):
        r = client.get(old)
        assert r.status_code == 301 and mode in r.headers["Location"]
    assert client.get("/signin").headers["Location"].endswith("/login")
    login(client)
    assert client.get("/dashboard").status_code == 200
    assert client.get("/account").status_code == 200


def test_login_defaults_to_dashboard(client):
    r = client.post("/auth/session", json={"devEmail": "a@example.com"})
    assert r.get_json()["next"] == "/assess"  # no next given to the API: module default
    login(client)
    assert client.get("/login").headers["Location"].endswith("/dashboard")


def test_saved_answers_and_profile(client):
    login(client)
    assert client.get("/api/me/answers/register").get_json() == {"answers": None}
    assert client.put("/api/me/answers/register", json=BASE).status_code == 204
    assert client.get("/api/me/answers/register").get_json()["answers"]["fsa"] == "P3A"
    assert client.post("/api/me/opened/allocator").status_code == 204
    assert client.put("/api/me/answers/nope", json={}).status_code == 404
    assert client.put("/api/me/profile", json={"business_name": "Corner Shop"}).get_json()["business_name"] == "Corner Shop"
    html = client.get("/dashboard").data.decode()
    assert "Corner Shop" in html and "Answers saved" in html and "Opened" in html
    r = client.put("/api/me/answers/register", json=BASE, headers={"Origin": "https://evil.example"})
    assert r.status_code == 403


def test_answers_are_per_account(app):
    a, b = app.test_client(), app.test_client()
    login(a, "a@example.com")
    login(b, "b@example.com")
    a.put("/api/me/answers/register", json=BASE)
    assert b.get("/api/me/answers/register").get_json()["answers"] is None


def test_delete_account_removes_everything(app, client):
    login(client)
    client.put("/api/me/answers/register", json=BASE)
    client.post("/api/allocate", json={"sector": "retail", "employees": 4, "spending": SPEND, "deliberate": ["compliance"],
                                       "revenue_trend": "up", "profit_status": "making", "learn": True,
                                       "grants": [{"name": "X", "amount": 5000}]})
    users = app.extensions["sf_users"]
    assert users.backend.users and users.backend.records
    assert client.post("/api/me/delete", json={}).status_code == 200
    assert not users.backend.users and not users.backend.records
    assert client.get("/dashboard").status_code == 302  # signed out
