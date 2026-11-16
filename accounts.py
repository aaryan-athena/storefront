"""Server-side Firebase (optional): ID-token checks and the allocator's learning records.

Sign-in itself happens in the browser with the Firebase JS SDK; the server never sees a password.
This module is only needed for the allocator to *learn*: each signed-in business that opts in
leaves one anonymous record (sector, size, spending split, two performance answers) keyed by
their account, so one account can never count twice. Records are read back to build the learned
targets in engine.allocator.learn_target.

Enabled when FIREBASE_SERVICE_ACCOUNT is set to a service-account JSON file path or to the JSON
itself. Without it every method is a harmless no-op and the allocator uses industry averages.
"""

from __future__ import annotations

import json
import logging
import threading
import time

from engine.allocator import Record, TargetBelief, learn_target

log = logging.getLogger(__name__)

COLLECTION = "allocator_records"
CACHE_SECONDS = 600


class Accounts:
    def __init__(self, service_account: str | None = None):
        self._app = None
        self._db = None
        self._cache: tuple[float, list[Record]] | None = None
        self._lock = threading.Lock()
        if not service_account:
            return
        try:
            import firebase_admin
            from firebase_admin import credentials, firestore

            source = service_account.strip()
            info = json.loads(source) if source.startswith("{") else source
            self._app = firebase_admin.initialize_app(credentials.Certificate(info), name="storefront")
            self._db = firestore.client(self._app)
        except Exception:  # misconfiguration must not take the site down
            log.exception("FIREBASE_SERVICE_ACCOUNT is set but Firebase Admin could not start; learning is off")
            self._app = self._db = None

    @property
    def enabled(self) -> bool:
        return self._db is not None

    # ---- identity ----
    def uid_from_header(self, header: str | None) -> str | None:
        """The verified Firebase uid from an `Authorization: Bearer <id token>` header, or None."""
        if not self.enabled or not header or not header.startswith("Bearer "):
            return None
        try:
            from firebase_admin import auth
            return auth.verify_id_token(header[7:].strip(), app=self._app)["uid"]
        except Exception:
            return None

    # ---- learning records ----
    def save_record(self, uid: str, record: Record) -> None:
        if not self.enabled:
            return
        from firebase_admin import firestore
        self._db.collection(COLLECTION).document(uid).set({
            "sector": record.sector,
            "employees": int(record.employees),
            "shares": [float(x) for x in record.shares],
            "revenue_trend": record.revenue_trend,
            "profit_status": record.profit_status,
            "source": record.source,
            "followed": bool(record.followed),
            "updated": firestore.SERVER_TIMESTAMP,
        })
        self._cache = None

    def delete_record(self, uid: str) -> None:
        if self.enabled:
            self._db.collection(COLLECTION).document(uid).delete()
            self._cache = None

    def records(self) -> list[Record]:
        if not self.enabled:
            return []
        with self._lock:
            if self._cache and time.monotonic() - self._cache[0] < CACHE_SECONDS:
                return self._cache[1]
            out = []
            for snap in self._db.collection(COLLECTION).stream():
                d = snap.to_dict() or {}
                try:
                    out.append(Record(d["sector"], int(d["employees"]), tuple(d["shares"]),
                                      d["revenue_trend"], d["profit_status"],
                                      d.get("source", "intake"), bool(d.get("followed"))))
                except Exception:
                    continue  # skip anything malformed rather than fail every request
            self._cache = (time.monotonic(), out)
            return out

    def belief_for(self, sector: str, employees: int) -> TargetBelief:
        """The learned target for this segment; the industry average until enough data exists."""
        if not self.enabled:
            return TargetBelief.from_industry(sector)
        try:
            return learn_target(sector, employees, self.records())
        except Exception:
            log.exception("could not load learning records; using the industry average")
            return TargetBelief.from_industry(sector)
