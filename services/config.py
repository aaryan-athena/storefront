"""Settings, read from the environment (and a local .env file in development)."""

import base64
import json
import os
from dataclasses import dataclass, field

from dotenv import load_dotenv

load_dotenv()


def _flag(name, default=False):
    v = os.environ.get(name)
    return default if v is None else v.strip().lower() in ("1", "true", "yes", "on")


@dataclass
class Settings:
    # Firebase web app config (public; sent to the browser for sign-in)
    web_config: dict = field(default_factory=dict)
    # Firebase Admin credentials (secret; server only)
    service_account_file: str = ""
    service_account_info: dict | None = None
    project_id: str = ""
    admin_emails: frozenset = frozenset()
    session_days: int = 5
    cache_seconds: int = 60
    cookie_secure: bool | None = None   # None = secure whenever the request arrived over HTTPS
    dev_fake_auth: bool = False
    secret_key: str = ""
    support_email: str = ""

    @property
    def firebase_web_ready(self):
        return bool(self.web_config.get("apiKey") and self.web_config.get("projectId"))

    @property
    def firebase_admin_ready(self):
        return bool(self.service_account_file or self.service_account_info or self.project_id)


def _service_account():
    raw = os.environ.get("FIREBASE_SERVICE_ACCOUNT_JSON", "").strip()
    legacy = os.environ.get("FIREBASE_SERVICE_ACCOUNT", "").strip()  # origin/main name: path or JSON
    if not raw and legacy.startswith("{"):
        raw = legacy
    if not raw:
        return None
    if not raw.startswith("{"):
        raw = base64.b64decode(raw).decode("utf-8")
    return json.loads(raw)


def load_settings():
    web = {
        "apiKey": os.environ.get("FIREBASE_API_KEY", ""),
        "authDomain": os.environ.get("FIREBASE_AUTH_DOMAIN", ""),
        "projectId": os.environ.get("FIREBASE_PROJECT_ID", ""),
        "storageBucket": os.environ.get("FIREBASE_STORAGE_BUCKET", ""),
        "messagingSenderId": os.environ.get("FIREBASE_MESSAGING_SENDER_ID", ""),
        "appId": os.environ.get("FIREBASE_APP_ID", ""),
    }
    secure = os.environ.get("SESSION_COOKIE_SECURE")
    return Settings(
        web_config={k: v for k, v in web.items() if v},
        service_account_file=(os.environ.get("FIREBASE_SERVICE_ACCOUNT_FILE", "").strip()
                              or (lambda v: "" if v.startswith("{") else v)(os.environ.get("FIREBASE_SERVICE_ACCOUNT", "").strip())),
        service_account_info=_service_account(),
        project_id=web["projectId"],
        admin_emails=frozenset(e.strip().lower() for e in os.environ.get("ADMIN_EMAILS", "").split(",") if e.strip()),
        session_days=max(1, min(14, int(os.environ.get("SESSION_DAYS", "5")))),
        cache_seconds=max(0, int(os.environ.get("GRANTS_CACHE_SECONDS", "60"))),
        cookie_secure=None if secure is None else _flag("SESSION_COOKIE_SECURE"),
        dev_fake_auth=_flag("DEV_FAKE_AUTH"),
        secret_key=os.environ.get("SECRET_KEY", ""),
        support_email=os.environ.get("SUPPORT_EMAIL", "").strip(),
    )
