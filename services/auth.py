"""Authentication with Firebase Auth and server-verified session cookies.

The browser signs in with the Firebase JS SDK and sends the resulting ID token to /auth/session once.
The server verifies it and exchanges it for a Firebase *session cookie* (HttpOnly), which it then
verifies on every protected page and API call. Page gating is therefore enforced on the server, not
just hidden in the browser.

Admins: users whose Firebase custom claim `admin` is true, or whose verified email is in ADMIN_EMAILS.

DEV_FAKE_AUTH=1 replaces Firebase with a signed local cookie for development without a Firebase
project. It only accepts requests from this machine (loopback addresses).
"""

import datetime
import functools
import secrets
import time
from dataclasses import dataclass

from flask import current_app, g, jsonify, redirect, request, url_for

SESSION_COOKIE = "__session"
LOOPBACK = {"127.0.0.1", "::1", "localhost"}


@dataclass(frozen=True)
class User:
    uid: str
    email: str
    name: str
    email_verified: bool
    is_admin: bool
    provider: str = "password"   # Firebase sign-in provider: "password", "google.com", or "dev"

    @property
    def display_name(self):
        return self.name or (self.email.split("@")[0] if self.email else "Account")

    @property
    def initials(self):
        parts = [p for p in self.display_name.replace(".", " ").replace("_", " ").split() if p]
        return ("".join(p[0] for p in parts[:2]) or "?").upper()


def _socket_addr():
    """The real peer address, ignoring X-Forwarded-For (which ProxyFix would otherwise trust)."""
    orig = request.environ.get("werkzeug.proxy_fix.orig") or {}
    return orig.get("REMOTE_ADDR") or request.environ.get("REMOTE_ADDR")


def _is_local():
    return _socket_addr() in LOOPBACK and not request.headers.get("X-Forwarded-For")


class AuthError(Exception):
    pass


class FirebaseAuthBackend:
    name = "firebase"

    def __init__(self, settings):
        from .firebase import auth_module
        self.settings = settings
        self.auth = auth_module(settings)

    def create_session(self, payload):
        id_token = payload.get("idToken")
        if not isinstance(id_token, str) or not id_token:
            raise AuthError("Missing sign-in token.")
        try:
            claims = self.auth.verify_id_token(id_token)
        except Exception as exc:
            raise AuthError("The sign-in could not be verified. Please sign in again.") from exc
        # Only mint a session from a fresh sign-in, as Firebase recommends.
        if time.time() - claims.get("auth_time", 0) > 5 * 60:
            raise AuthError("Please sign in again.")
        expires = datetime.timedelta(days=self.settings.session_days)
        cookie = self.auth.create_session_cookie(id_token, expires_in=expires)
        return cookie, claims, expires

    def verify_fresh_token(self, id_token, uid):
        """Claims for a just-issued ID token belonging to `uid` (sensitive actions), else raise AuthError."""
        try:
            claims = self.auth.verify_id_token(id_token or "", check_revoked=True)
        except Exception as exc:
            raise AuthError("Please confirm your password again.") from exc
        if claims.get("uid") != uid or time.time() - claims.get("auth_time", 0) > 5 * 60:
            raise AuthError("Please confirm your password again.")
        return claims

    def delete_user(self, uid):
        self.auth.delete_user(uid)

    def verify(self, cookie, check_revoked=False):
        try:
            return self.auth.verify_session_cookie(cookie, check_revoked=check_revoked)
        except Exception:
            return None

    def revoke(self, uid):
        try:
            self.auth.revoke_refresh_tokens(uid)
        except Exception:
            pass


class DevAuthBackend:
    """Local-only stand-in for Firebase Auth. Never enable in production."""
    name = "dev"

    def __init__(self, settings):
        from itsdangerous import URLSafeTimedSerializer
        self.settings = settings
        self.signer = URLSafeTimedSerializer(settings.secret_key or secrets.token_hex(32), salt="storefront-dev-auth")

    def create_session(self, payload):
        if not _is_local():
            raise AuthError("Development sign-in only works on this computer.")
        email = str(payload.get("devEmail") or "").strip().lower()
        if "@" not in email or len(email) > 200:
            raise AuthError("Enter an email address.")
        name = str(payload.get("devName") or "").strip()[:80]
        claims = {"uid": "dev-" + email, "email": email, "name": name, "email_verified": True, "provider": "dev"}
        expires = datetime.timedelta(days=self.settings.session_days)
        return self.signer.dumps(claims), claims, expires

    def verify(self, cookie, check_revoked=False):
        if not _is_local():
            return None
        try:
            return self.signer.loads(cookie, max_age=self.settings.session_days * 86400)
        except Exception:
            return None

    def revoke(self, uid):
        pass

    def verify_fresh_token(self, id_token, uid):
        if not _is_local():
            raise AuthError("Development sign-in only works on this computer.")
        return {"uid": uid}

    def delete_user(self, uid):
        pass


def make_backend(settings):
    if settings.dev_fake_auth:
        return DevAuthBackend(settings)
    if settings.firebase_admin_ready:
        return FirebaseAuthBackend(settings)
    return None


def _user_from_claims(claims, settings):
    email = (claims.get("email") or "").lower()
    verified = bool(claims.get("email_verified"))
    admin = claims.get("admin") is True or (verified and email in settings.admin_emails)
    provider = (claims.get("firebase") or {}).get("sign_in_provider") or claims.get("provider") or "password"
    return User(claims.get("uid") or claims.get("user_id") or claims.get("sub") or "", email,
                claims.get("name") or "", verified, admin, provider)


def current_user(check_revoked=False):
    """The signed-in user for this request, or None."""
    key = "_sf_user_checked" if check_revoked else "_sf_user"
    if key in g:
        return g.get(key)
    user = None
    backend = current_app.extensions.get("sf_auth")
    cookie = request.cookies.get(SESSION_COOKIE)
    if backend and cookie:
        claims = backend.verify(cookie, check_revoked=check_revoked)
        if claims:
            user = _user_from_claims(claims, current_app.extensions["sf_settings"])
    setattr(g, key, user)
    return user


def cookie_secure():
    forced = current_app.extensions["sf_settings"].cookie_secure
    return request.is_secure if forced is None else forced


def safe_next(target):
    target = target or ""
    if not target.startswith("/") or target.startswith("//") or "\\" in target:
        return "/assess"
    return target


def same_origin():
    """Reject cross-site state-changing requests (defence in depth alongside SameSite=Lax)."""
    origin = request.headers.get("Origin")
    return origin is None or origin == request.host_url.rstrip("/")


def login_required(api=False):
    def deco(fn):
        @functools.wraps(fn)
        def wrapper(*args, **kwargs):
            if current_user() is None:
                if api:
                    return jsonify({"error": "Sign in to use this feature.", "login": url_for("login")}), 401
                return redirect(url_for("login", next=request.full_path.rstrip("?")))
            return fn(*args, **kwargs)
        return wrapper
    return deco


def admin_required(api=False):
    def deco(fn):
        @functools.wraps(fn)
        def wrapper(*args, **kwargs):
            # Admin actions re-check that the session has not been revoked.
            user = current_user(check_revoked=True)
            if user is None:
                if api:
                    return jsonify({"error": "Sign in to use this feature."}), 401
                return redirect(url_for("login", next=request.full_path.rstrip("?")))
            if not user.is_admin:
                if api:
                    return jsonify({"error": "This account is not an administrator."}), 403
                return redirect(url_for("assess"))
            if api and request.method not in ("GET", "HEAD") and not same_origin():
                return jsonify({"error": "Cross-site request refused."}), 403
            return fn(*args, **kwargs)
        return wrapper
    return deco
