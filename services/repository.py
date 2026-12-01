"""The grant store.

Firestore is the source of truth once the admin panel has seeded it. Until then (or when Firestore is
empty) the platform runs on the bundled seed data, read-only. Reads are cached in memory for
`cache_seconds`; admin writes clear this process's cache immediately, and other processes pick the
change up when their cache expires.
"""

import copy
import datetime
import threading
import time
from dataclasses import dataclass

from engine.seed import seed_documents

GRANTS_COLLECTION = "grants"
META_COLLECTION = "meta"
META_DOC = "catalogue"
_BATCH = 400  # Firestore allows 500 writes per batch


def _now_iso():
    return datetime.datetime.now(datetime.timezone.utc).replace(microsecond=0).isoformat()


@dataclass(frozen=True)
class Snapshot:
    docs: dict          # id -> program document (active and inactive)
    source: str         # "firestore" or "bundled"
    meta: dict
    loaded_at: float

    @property
    def active(self):
        return [d for d in self.docs.values() if d.get("active", True)]

    @property
    def dates_by_id(self):
        return {k: d.get("dates") or {} for k, d in self.docs.items()}

    @property
    def writable(self):
        return self.source == "firestore"


class MemoryBackend:
    """In-process store for tests and DEV_FAKE_AUTH local development."""

    def __init__(self):
        self._docs, self._meta = {}, {}
        self._lock = threading.Lock()

    def load_all(self):
        with self._lock:
            return copy.deepcopy(self._docs), copy.deepcopy(self._meta)

    def put(self, doc_id, doc):
        with self._lock:
            self._docs[doc_id] = copy.deepcopy(doc)

    def delete(self, doc_id):
        with self._lock:
            return self._docs.pop(doc_id, None) is not None

    def set_meta(self, meta):
        with self._lock:
            self._meta.update(copy.deepcopy(meta))

    def seed(self, docs, overwrite):
        with self._lock:
            written = 0
            for k, d in docs.items():
                if overwrite or k not in self._docs:
                    self._docs[k] = copy.deepcopy(d)
                    written += 1
            return written


class FirestoreBackend:
    def __init__(self, client):
        self.db = client

    def load_all(self):
        docs = {s.id: s.to_dict() for s in self.db.collection(GRANTS_COLLECTION).stream()}
        meta_snap = self.db.collection(META_COLLECTION).document(META_DOC).get()
        return docs, (meta_snap.to_dict() or {}) if meta_snap.exists else {}

    def put(self, doc_id, doc):
        self.db.collection(GRANTS_COLLECTION).document(doc_id).set(doc)

    def delete(self, doc_id):
        ref = self.db.collection(GRANTS_COLLECTION).document(doc_id)
        if not ref.get().exists:
            return False
        ref.delete()
        return True

    def set_meta(self, meta):
        self.db.collection(META_COLLECTION).document(META_DOC).set(meta, merge=True)

    def seed(self, docs, overwrite):
        existing = set() if overwrite else {r.id for r in self.db.collection(GRANTS_COLLECTION).list_documents()}
        todo = [(k, d) for k, d in docs.items() if overwrite or k not in existing]
        for i in range(0, len(todo), _BATCH):
            batch = self.db.batch()
            for k, d in todo[i:i + _BATCH]:
                batch.set(self.db.collection(GRANTS_COLLECTION).document(k), d)
            batch.commit()
        return len(todo)


class GrantStore:
    def __init__(self, backend, cache_seconds=60):
        self.backend = backend
        self.cache_seconds = cache_seconds
        self._snap = None
        self._lock = threading.Lock()

    def snapshot(self):
        with self._lock:
            snap = self._snap
            if snap is None or time.monotonic() - snap.loaded_at > self.cache_seconds:
                snap = self._snap = self._load()
            return snap

    def invalidate(self):
        with self._lock:
            self._snap = None

    def _load(self):
        if self.backend is not None:
            try:
                docs, meta = self.backend.load_all()
            except Exception as exc:  # Firestore unreachable: keep serving, say so in the admin panel
                return Snapshot(seed_documents(), "bundled", {"error": f"Firestore unavailable: {exc}"},
                                time.monotonic())
            if docs:
                return Snapshot(docs, "firestore", meta, time.monotonic())
            return Snapshot(seed_documents(), "bundled", meta, time.monotonic())
        return Snapshot(seed_documents(), "bundled", {"error": "Firestore is not configured."}, time.monotonic())

    # ---- writes (admin) ----
    def _require_backend(self):
        if self.backend is None:
            raise StoreError("Firestore is not configured. Add the Firebase settings to .env.")

    def seed(self, user_email, overwrite=False):
        self._require_backend()
        docs = seed_documents()
        stamp = _now_iso()
        for d in docs.values():
            d["updated_at"], d["updated_by"] = stamp, f"seed ({user_email})"
        written = self.backend.seed(docs, overwrite)
        self.backend.set_meta({"seeded_at": stamp, "seeded_by": user_email, "seed_count": len(docs),
                               "last_seed_written": written, "last_seed_overwrite": bool(overwrite)})
        self.invalidate()
        return {"written": written, "total": len(docs), "overwrite": bool(overwrite)}

    def save(self, doc_id, doc, user_email):
        self._require_backend()
        if not self.snapshot().writable:
            raise StoreError("Seed Firestore first. Until it is seeded the platform runs on the bundled data, "
                             "and saving a single program would replace all of it.")
        doc = copy.deepcopy(doc)
        doc["updated_at"], doc["updated_by"] = _now_iso(), user_email
        self.backend.put(doc_id, doc)
        self.backend.set_meta({"updated_at": doc["updated_at"], "updated_by": user_email})
        self.invalidate()
        return doc

    def delete(self, doc_id, user_email):
        self._require_backend()
        if not self.snapshot().writable:
            raise StoreError("Seed Firestore first.")
        if len(self.snapshot().docs) <= 1:
            raise StoreError("This is the last program; deleting it would switch the platform back to the bundled data.")
        ok = self.backend.delete(doc_id)
        if ok:
            self.backend.set_meta({"updated_at": _now_iso(), "updated_by": user_email})
        self.invalidate()
        return ok


class StoreError(Exception):
    pass
