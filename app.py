"""Storefront web platform.

Public:     /  (landing), /methodology, /privacy, /login  (/signin, /signup, /register, /reset redirect here)
Signed in:  /dashboard, /account, /assess (Stage 1 matching), /allocate (Stage 2 spending plan),
            /programs (catalogue)
Admins:     /admin (manage programs and intake dates; seed Firestore)

Run locally:  python app.py   (then open http://127.0.0.1:5000). Configuration is read from .env.
"""

import os

from flask import Flask, abort, jsonify, make_response, redirect, render_template, request, url_for
from werkzeug.middleware.proxy_fix import ProxyFix

import engine
from engine.allocator import CATEGORIES
from engine.catalogue import KINDS, LEVELS, catalogue, site_stats
from engine.clock import live_status, next_intake_summary, now_ontario
from engine.seed import EDITABLE_FIELDS
from engine.stage2 import BUCKETS, PROFITS, STAGE2_SECTORS, TRENDS, run_allocation
from engine.validation import RULE_KEYS, STATUSES, validate_grant
from services.auth import (SESSION_COOKIE, AuthError, admin_required, cookie_secure, current_user,
                           login_required, make_backend, safe_next, same_origin)
from services.config import load_settings
from services.repository import FirestoreBackend, GrantStore, MemoryBackend, StoreError
from services.userdata import SERVICES, FirestoreUserBackend, MemoryUserBackend, UserData


def create_app(settings=None, store=None, userdata=None):
    settings = settings or load_settings()
    app = Flask(__name__)
    app.json.sort_keys = False
    app.wsgi_app = ProxyFix(app.wsgi_app, x_for=1, x_proto=1, x_host=1)

    if store is None or userdata is None:
        if settings.dev_fake_auth:
            grants_backend, users_backend = MemoryBackend(), MemoryUserBackend()
        elif settings.firebase_admin_ready:
            from services.firebase import firestore_client
            client = firestore_client(settings)
            grants_backend, users_backend = FirestoreBackend(client), FirestoreUserBackend(client)
        else:
            grants_backend = users_backend = None
        store = store or GrantStore(grants_backend, settings.cache_seconds)
        userdata = userdata or UserData(users_backend)
    app.extensions["sf_settings"] = settings
    app.extensions["sf_store"] = store
    app.extensions["sf_users"] = userdata
    app.extensions["sf_auth"] = make_backend(settings)
    register_routes(app)
    return app


FORM = {
    "org_types": engine.ORG_TYPES, "sectors": engine.SECTORS, "premises": engine.PREMISES,
    "revenue_bands": engine.REVENUE_BANDS, "age_bands": engine.AGE_BANDS,
    "ownership": engine.OWNERSHIP, "expenses": engine.EXPENSES,
}


def register_routes(app):
    def store():
        return app.extensions["sf_store"]

    def settings():
        return app.extensions["sf_settings"]

    def users():
        return app.extensions["sf_users"]

    @app.context_processor
    def inject_common():
        snap = store().snapshot()
        stats = site_stats(snap.active, snap.dates_by_id)
        return {
            "user": current_user(),
            "stats": stats,
            "program_count": stats["programs"],
            "sources_verified": engine.SOURCES_VERIFIED,
            "current_year": now_ontario().year,
            "form": FORM,
            "support_email": settings().support_email,
            "learning_enabled": users().enabled,
        }

    @app.after_request
    def headers(resp):
        if request.path.startswith(("/api/", "/auth/", "/admin")) or current_user() is not None:
            resp.headers["Cache-Control"] = "no-store"
        resp.headers.setdefault("X-Content-Type-Options", "nosniff")
        resp.headers.setdefault("Referrer-Policy", "strict-origin-when-cross-origin")
        resp.headers.setdefault("X-Frame-Options", "DENY")
        return resp

    # ---------------- public pages ----------------
    @app.get("/")
    def landing():
        return render_template("landing.html", active="home")

    @app.get("/methodology")
    def methodology():
        return render_template("methodology.html", standalone=True, active="methodology")

    @app.get("/privacy")
    def privacy():
        return render_template("privacy.html", active="privacy")

    @app.get("/signin")
    @app.get("/signup")
    @app.get("/register")
    @app.get("/reset")
    def auth_aliases():
        """origin/main's separate account pages are now tabs of /login."""
        mode = {"/signup": "signup", "/register": "signup", "/reset": "reset"}.get(request.path)
        args = {k: v for k, v in (("mode", mode), ("next", request.args.get("next"))) if v}
        return redirect(url_for("login", **args), 301)

    @app.get("/login")
    def login():
        nxt = safe_next(request.args.get("next") or url_for("dashboard"))
        if current_user() is not None and not request.args.get("signed_out"):
            return redirect(nxt)
        s = settings()
        return render_template("login.html", active="login", next_url=nxt,
                               firebase_config=s.web_config if s.firebase_web_ready else None,
                               dev_auth=s.dev_fake_auth,
                               auth_ready=app.extensions["sf_auth"] is not None)

    # ---------------- auth ----------------
    @app.post("/auth/session")
    def auth_session():
        if not same_origin():
            return jsonify({"error": "Cross-site request refused."}), 403
        backend = app.extensions["sf_auth"]
        if backend is None:
            return jsonify({"error": "Sign-in is not configured on this server. Add the Firebase settings to .env."}), 503
        payload = request.get_json(silent=True) or {}
        try:
            cookie, _claims, expires = backend.create_session(payload)
        except AuthError as exc:
            return jsonify({"error": str(exc)}), 401
        resp = jsonify({"ok": True, "next": safe_next(payload.get("next"))})
        resp.set_cookie(SESSION_COOKIE, cookie, max_age=int(expires.total_seconds()), httponly=True,
                        secure=cookie_secure(), samesite="Lax", path="/")
        return resp

    @app.post("/auth/logout")
    def auth_logout():
        if not same_origin():
            return jsonify({"error": "Cross-site request refused."}), 403
        user = current_user()
        backend = app.extensions["sf_auth"]
        if user and backend and request.args.get("everywhere"):
            backend.revoke(user.uid)
        resp = make_response(redirect(url_for("login", signed_out=1)))
        resp.delete_cookie(SESSION_COOKIE, path="/")
        return resp

    # ---------------- signed-in account pages ----------------
    @app.get("/dashboard")
    @login_required()
    def dashboard():
        prof = users().profile(current_user().uid)
        return render_template("dashboard.html", active="dashboard", profile=prof,
                               opened=prof.get("opened") or {}, saved=prof.get("saved") or {})

    @app.get("/account")
    @login_required()
    def account():
        u = current_user()
        s = settings()
        return render_template("account.html", active="account", profile=users().profile(u.uid),
                               has_record=users().has_record(u.uid),
                               firebase_config=s.web_config if s.firebase_web_ready else None)

    # ---------------- signed-in modules ----------------
    @app.get("/assess")
    @login_required()
    def assess():
        return render_template("assess.html", active="assess")

    @app.get("/allocate")
    @login_required()
    def allocate():
        return render_template("allocate.html", active="allocate", sectors=STAGE2_SECTORS, buckets=BUCKETS,
                               trends=TRENDS, profits=PROFITS)

    @app.get("/programs")
    @login_required()
    def programs():
        snap = store().snapshot()
        return render_template("programs.html", programs=catalogue(snap.active, snap.dates_by_id),
                               levels=LEVELS, kinds=KINDS, active="programs")

    # ---------------- signed-in APIs ----------------
    @app.post("/api/match")
    @login_required(api=True)
    def api_match():
        payload = request.get_json(silent=True)
        if not isinstance(payload, dict):
            abort(400, description="Expected a JSON object.")
        snap = store().snapshot()
        result = engine.run_assessment(payload, snap.active, snap.dates_by_id)
        return jsonify(result), (422 if "errors" in result else 200)

    @app.post("/api/allocate")
    @login_required(api=True)
    def api_allocate():
        payload = request.get_json(silent=True)
        if not isinstance(payload, dict):
            abort(400, description="Expected a JSON object.")
        snap = store().snapshot()
        result, record = run_allocation(payload, {d["id"]: d for d in snap.active}, users().belief_for)
        if "errors" in result:
            return jsonify(result), 422
        result["saved_for_learning"] = False
        if record is not None and payload.get("learn") is True and users().enabled:
            try:
                users().save_record(current_user().uid, record)
                result["saved_for_learning"] = True
            except Exception:
                app.logger.exception("could not save a learning record")
        return jsonify(result)

    # ---------------- the signed-in account's own data ----------------
    max_answers_bytes = 32_000

    def refuse_cross_site():
        return None if same_origin() else (jsonify({"error": "Cross-site request refused."}), 403)

    @app.get("/api/me/answers/<service>")
    @login_required(api=True)
    def api_me_answers(service):
        if service not in SERVICES:
            abort(404)
        return jsonify({"answers": users().answers(current_user().uid, service)})

    @app.put("/api/me/answers/<service>")
    @login_required(api=True)
    def api_me_save_answers(service):
        if service not in SERVICES:
            abort(404)
        if (bad := refuse_cross_site()):
            return bad
        if (request.content_length or 0) > max_answers_bytes:
            return jsonify({"error": "Too large."}), 413
        payload = request.get_json(silent=True)
        if not isinstance(payload, dict):
            abort(400, description="Expected a JSON object.")
        users().save_answers(current_user().uid, service, payload)
        return "", 204

    @app.post("/api/me/opened/<service>")
    @login_required(api=True)
    def api_me_opened(service):
        if service not in SERVICES:
            abort(404)
        if (bad := refuse_cross_site()):
            return bad
        users().touch(current_user().uid, service)
        return "", 204

    @app.put("/api/me/profile")
    @login_required(api=True)
    def api_me_profile():
        if (bad := refuse_cross_site()):
            return bad
        payload = request.get_json(silent=True) or {}
        name = str(payload.get("business_name") or "").strip()
        if len(name) > 120:
            return jsonify({"errors": [{"field": "business_name", "message": "Keep the business name under 120 characters."}]}), 422
        users().set_business_name(current_user().uid, name)
        return jsonify({"ok": True, "business_name": name})

    @app.delete("/api/me/record")
    @login_required(api=True)
    def api_me_delete_record():
        if (bad := refuse_cross_site()):
            return bad
        users().delete_record(current_user().uid)
        return "", 204

    @app.post("/api/me/delete")
    @login_required(api=True)
    def api_me_delete():
        """Delete the account and everything held for it. Needs a fresh sign-in (password or Google)."""
        if (bad := refuse_cross_site()):
            return bad
        u = current_user()
        backend = app.extensions["sf_auth"]
        payload = request.get_json(silent=True) or {}
        try:
            backend.verify_fresh_token(payload.get("idToken"), u.uid)
        except AuthError as exc:
            return jsonify({"error": str(exc)}), 401
        users().delete_everything(u.uid)
        try:
            backend.delete_user(u.uid)
        except Exception:
            app.logger.exception("could not delete the Firebase user")
            return jsonify({"error": "Your data was removed, but the sign-in account could not be deleted. Try again."}), 502
        resp = jsonify({"ok": True})
        resp.delete_cookie(SESSION_COOKIE, path="/")
        return resp

    @app.get("/api/fsa/<code>")
    @login_required(api=True)
    def api_fsa(code):
        return jsonify(engine.lookup_fsa(code[:3]))

    @app.get("/api/programs")
    @login_required(api=True)
    def api_programs():
        snap = store().snapshot()
        keep = ("id", "name", "body", "level", "instrument", "how_you_get_it", "amount_text", "url",
                "rules", "check_first", "status", "dates")
        return jsonify({"sources_verified": engine.SOURCES_VERIFIED,
                        "programs": [{k: g.get(k) for k in keep} for g in snap.active]})

    # ---------------- admin ----------------
    @app.get("/admin")
    @admin_required()
    def admin():
        return render_template("admin.html", active="admin", rule_keys=sorted(RULE_KEYS), statuses=STATUSES,
                               buckets=BUCKETS, editable_fields=EDITABLE_FIELDS)

    def admin_row(d, now):
        status, status_text = live_status(d, d.get("dates"), now)
        return {**d, "live_status": status, "live_status_text": status_text,
                "intake_summary": next_intake_summary(d.get("dates"), now)}

    @app.get("/api/admin/grants")
    @admin_required(api=True)
    def api_admin_grants():
        snap = store().snapshot()
        now = now_ontario()
        return jsonify({
            "source": snap.source, "writable": snap.writable, "meta": snap.meta,
            "firestore_configured": store().backend is not None,
            "grants": sorted((admin_row(d, now) for d in snap.docs.values()), key=lambda d: d["name"].lower()),
        })

    def clean_doc(doc_id, payload):
        doc = {k: payload.get(k) for k in EDITABLE_FIELDS}
        doc["id"] = doc_id
        for f in ("name", "body", "level", "instrument", "how_you_get_it", "amount_text", "url"):
            doc[f] = (doc[f] or "").strip() if isinstance(doc[f], str) else doc[f]
        doc["typical_source"] = (doc.get("typical_source") or "").strip() or None
        doc["prior_source"] = (doc.get("prior_source") or "").strip() or "placeholder"
        doc["check_first"] = [c.strip() for c in (doc.get("check_first") or []) if isinstance(c, str) and c.strip()]
        doc["rules"] = doc.get("rules") if isinstance(doc.get("rules"), dict) else {}
        dates = doc.get("dates") if isinstance(doc.get("dates"), dict) else {}
        windows = [{"opens": (w.get("opens") or None), "closes": (w.get("closes") or None)}
                   for w in dates.get("windows") or [] if isinstance(w, dict) and (w.get("opens") or w.get("closes"))]
        deadlines = [str(x).strip() for x in dates.get("deadlines") or [] if str(x).strip()]
        doc["dates"] = {k: v for k, v in (("windows", windows), ("deadlines", deadlines)) if v}
        allowed = [b for b in (doc.get("allowed_buckets") or []) if b in CATEGORIES]
        doc["allowed_buckets"] = allowed or None
        doc["active"] = doc.get("active") is not False
        return doc

    @app.put("/api/admin/grants/<grant_id>")
    @admin_required(api=True)
    def api_admin_save(grant_id):
        payload = request.get_json(silent=True)
        if not isinstance(payload, dict):
            abort(400, description="Expected a JSON object.")
        doc = clean_doc(grant_id, payload)
        errors = validate_grant(doc)
        if errors:
            return jsonify({"errors": errors}), 422
        if payload.get("create") and grant_id in store().snapshot().docs:
            return jsonify({"errors": [f"A program with ID {grant_id} already exists."]}), 409
        try:
            saved = store().save(grant_id, doc, current_user().email)
        except StoreError as exc:
            return jsonify({"errors": [str(exc)]}), 409
        return jsonify({"ok": True, "grant": admin_row(saved, now_ontario())})

    @app.delete("/api/admin/grants/<grant_id>")
    @admin_required(api=True)
    def api_admin_delete(grant_id):
        try:
            ok = store().delete(grant_id, current_user().email)
        except StoreError as exc:
            return jsonify({"errors": [str(exc)]}), 409
        return (jsonify({"ok": True}), 200) if ok else (jsonify({"errors": ["Program not found."]}), 404)

    @app.post("/api/admin/seed")
    @admin_required(api=True)
    def api_admin_seed():
        payload = request.get_json(silent=True) or {}
        try:
            result = store().seed(current_user().email, overwrite=payload.get("overwrite") is True)
        except StoreError as exc:
            return jsonify({"errors": [str(exc)]}), 409
        except Exception as exc:  # surface Firestore permission/config problems to the admin
            return jsonify({"errors": [f"Seeding failed: {exc}"]}), 502
        return jsonify({"ok": True, **result})

    # ---------------- misc ----------------
    @app.get("/healthz")
    def healthz():
        snap = store().snapshot()
        return {"ok": True, "programs": len(snap.active), "source": snap.source}

    @app.errorhandler(400)
    def bad_request(err):
        return jsonify({"error": getattr(err, "description", "Bad request")}), 400

    @app.errorhandler(404)
    def not_found(err):
        if request.path.startswith("/api/"):
            return jsonify({"error": "Not found"}), 404
        return render_template("404.html"), 404


app = create_app()

if __name__ == "__main__":
    app.run(host="127.0.0.1", port=int(os.environ.get("PORT", 5000)),
            debug=os.environ.get("FLASK_DEBUG") == "1")
