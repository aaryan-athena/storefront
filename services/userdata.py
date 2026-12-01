"""Per-account data, kept server-side in Firestore (or in memory for tests and DEV_FAKE_AUTH).

Ported from origin/main's accounts.py, which kept the same data with browser-side Firebase access;
here every read and write goes through the server, so Firestore rules can deny browsers entirely.

  users/{uid}             answers per service ("register" = Stage 1, "allocator" = Stage 2),
                          when each service was last opened, and an optional business name.
  allocator_records/{uid} one anonymous learning record per account (opt-in): sector, size,
                          spending *shares* and two performance answers. Read back to learn
                          the Stage 2 targets (engine.allocator.learn_target).
"""

import copy
import datetime
import logging
import threading
import time

from engine.allocator import Record, TargetBelief, learn_target

log = logging.getLogger(__name__)

USERS = "users"
RECORDS = "allocator_records"
SERVICES = ("register", "allocator")
RECORDS_CACHE_SECONDS = 600


def _now_iso():
    return datetime.datetime.now(datetime.timezone.utc).replace(microsecond=0).isoformat()


def _record_doc(record):
    return {"sector": record.sector, "employees": int(record.employees),
            "shares": [float(x) for x in record.shares], "revenue_trend": record.revenue_trend,
            "profit_status": record.profit_status, "source": record.source,
            "followed": bool(record.followed), "updated": _now_iso()}


def _record_from(d):
    return Record(d["sector"], int(d["employees"]), tuple(d["shares"]), d["revenue_trend"],
                  d["profit_status"], d.get("source", "intake"), bool(d.get("followed")))


class MemoryUserBackend:
    def __init__(self):
        self.users, self.records = {}, {}
        self.lock = threading.Lock()

    def get_user(self, uid):
        with self.lock:
            return copy.deepcopy(self.users.get(uid) or {})

    def merge_user(self, uid, data):
        with self.lock:
            doc = self.users.setdefault(uid, {})
            for k, v in data.items():
                if isinstance(v, dict) and isinstance(doc.get(k), dict):
                    doc[k].update(copy.deepcopy(v))
                else:
                    doc[k] = copy.deepcopy(v)

    def delete_user(self, uid):
        with self.lock:
            self.users.pop(uid, None)

    def put_record(self, uid, doc):
        with self.lock:
            self.records[uid] = copy.deepcopy(doc)

    def get_record(self, uid):
        with self.lock:
            return copy.deepcopy(self.records.get(uid))

    def delete_record(self, uid):
        with self.lock:
            self.records.pop(uid, None)

    def all_records(self):
        with self.lock:
            return list(copy.deepcopy(self.records).values())


class FirestoreUserBackend:
    def __init__(self, client):
        self.db = client

    def get_user(self, uid):
        snap = self.db.collection(USERS).document(uid).get()
        return (snap.to_dict() or {}) if snap.exists else {}

    def merge_user(self, uid, data):
        self.db.collection(USERS).document(uid).set(data, merge=True)

    def delete_user(self, uid):
        self.db.collection(USERS).document(uid).delete()

    def put_record(self, uid, doc):
        self.db.collection(RECORDS).document(uid).set(doc)

    def get_record(self, uid):
        snap = self.db.collection(RECORDS).document(uid).get()
        return snap.to_dict() if snap.exists else None

    def delete_record(self, uid):
        self.db.collection(RECORDS).document(uid).delete()

    def all_records(self):
        return [s.to_dict() or {} for s in self.db.collection(RECORDS).stream()]


class UserData:
    def __init__(self, backend):
        self.backend = backend
        self._records = None
        self._lock = threading.Lock()

    @property
    def enabled(self):
        return self.backend is not None

    # ---- profile, answers, last opened ----
    def profile(self, uid):
        return self.backend.get_user(uid) if self.enabled else {}

    def save_answers(self, uid, service, answers):
        if self.enabled:
            self.backend.merge_user(uid, {"answers": {service: answers}, "saved": {service: _now_iso()}})

    def answers(self, uid, service):
        return (self.profile(uid).get("answers") or {}).get(service)

    def touch(self, uid, service):
        if self.enabled:
            self.backend.merge_user(uid, {"opened": {service: _now_iso()}})

    def set_business_name(self, uid, name):
        if self.enabled:
            self.backend.merge_user(uid, {"business_name": name})

    # ---- learning records ----
    def save_record(self, uid, record):
        if self.enabled:
            self.backend.put_record(uid, _record_doc(record))
            self._records = None

    def has_record(self, uid):
        return self.enabled and self.backend.get_record(uid) is not None

    def delete_record(self, uid):
        if self.enabled:
            self.backend.delete_record(uid)
            self._records = None

    def records(self):
        if not self.enabled:
            return []
        with self._lock:
            if self._records and time.monotonic() - self._records[0] < RECORDS_CACHE_SECONDS:
                return self._records[1]
            out = []
            for d in self.backend.all_records():
                try:
                    out.append(_record_from(d))
                except Exception:
                    continue  # skip anything malformed rather than fail every request
            self._records = (time.monotonic(), out)
            return out

    def belief_for(self, sector, employees):
        """The learned target for this segment; the industry average until enough data exists."""
        try:
            return learn_target(sector, employees, self.records())
        except Exception:
            log.exception("could not load learning records; using the industry average")
            return TargetBelief.from_industry(sector)

    # ---- account deletion ----
    def delete_everything(self, uid):
        if self.enabled:
            self.backend.delete_record(uid)
            self.backend.delete_user(uid)
            self._records = None
