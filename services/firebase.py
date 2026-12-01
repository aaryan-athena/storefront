"""Lazy Firebase Admin initialisation (Auth + Firestore)."""

import threading

_lock = threading.Lock()
_app = None


def get_app(settings):
    global _app
    with _lock:
        if _app is None:
            import firebase_admin
            from firebase_admin import credentials

            if settings.service_account_info:
                cred = credentials.Certificate(settings.service_account_info)
            elif settings.service_account_file:
                cred = credentials.Certificate(settings.service_account_file)
            else:  # e.g. Cloud Run with a service identity
                cred = credentials.ApplicationDefault()
            opts = {"projectId": settings.project_id} if settings.project_id else None
            _app = firebase_admin.initialize_app(cred, opts)
        return _app


def firestore_client(settings):
    from firebase_admin import firestore
    return firestore.client(get_app(settings))


def auth_module(settings):
    from firebase_admin import auth
    get_app(settings)
    return auth
