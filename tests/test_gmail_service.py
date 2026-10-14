"""
Tests for gmail_service credential handling.

No Google API calls are made — google.auth / googleapiclient are stubbed at
import time inside each test.
"""

import pytest

from veronica.integrations import gmail_service as gs


# ---------------------------------------------------------------------------
# _is_auth_failure — decides whether token.json gets deleted
# ---------------------------------------------------------------------------

DEAD_GRANT = [
    Exception("invalid_grant: Token has been expired or revoked."),
    Exception("invalid_client"),
    Exception("unauthorized_client"),
    Exception("The invalid_token was rejected"),
]

TRANSIENT = [
    ConnectionError("Failed to establish a new connection"),
    TimeoutError("timed out"),
    Exception("503 Service Unavailable"),
    Exception("Temporary failure in name resolution"),
    OSError("[Errno 11001] getaddrinfo failed"),
]


@pytest.mark.parametrize("exc", DEAD_GRANT)
def test_dead_grant_is_recognised_as_auth_failure(exc):
    assert gs._is_auth_failure(exc) is True


@pytest.mark.parametrize("exc", TRANSIENT)
def test_transient_errors_are_not_auth_failures(exc):
    """
    Misclassifying these deletes the user's token and forces a full
    re-authentication just because the network blipped.
    """
    assert gs._is_auth_failure(exc) is False


# ---------------------------------------------------------------------------
# _is_rate_limit_error
# ---------------------------------------------------------------------------

@pytest.mark.parametrize(
    "exc",
    [Exception("429 Too Many Requests"), Exception("rate_limit exceeded"),
     Exception("Quota exceeded for quota metric")],
)
def test_rate_limit_errors_detected(exc):
    assert gs._is_rate_limit_error(exc) is True


def test_ordinary_error_is_not_rate_limit():
    assert gs._is_rate_limit_error(ValueError("bad address")) is False


def test_auth_failure_and_rate_limit_are_distinct():
    """A 429 must not be mistaken for a dead grant and delete the token."""
    exc = Exception("429 Too Many Requests")
    assert gs._is_rate_limit_error(exc) is True
    assert gs._is_auth_failure(exc) is False


# ---------------------------------------------------------------------------
# Token retention policy on refresh failure
# ---------------------------------------------------------------------------

class _FakeCreds:
    """Minimal stand-in for google.oauth2.credentials.Credentials."""

    def __init__(self, *, valid=False, expired=True, refresh_token="rt", raises=None):
        self.valid = valid
        self.expired = expired
        self.refresh_token = refresh_token
        self._raises = raises
        self.refreshed = False

    def refresh(self, _request):
        self.refreshed = True
        if self._raises:
            raise self._raises
        self.valid = True
        self.expired = False

    def to_json(self):
        return '{"token": "refreshed"}'


@pytest.fixture
def gmail_env(tmp_path, monkeypatch):
    """
    Point gmail_service at a temp token.json and stub the Google imports that
    get_gmail_service performs lazily.
    """
    import sys
    import types

    monkeypatch.setattr(gs, "_TOKEN_PATH", tmp_path / "token.json")
    monkeypatch.setattr(gs, "_CREDENTIALS_PATH", tmp_path / "credentials.json")
    monkeypatch.setattr(gs, "_CONTACTS_PATH", tmp_path / "contacts.json")
    monkeypatch.setattr(gs, "_ensure_env", lambda: None)

    state = {"creds": None, "built": False}

    # google.auth.transport.requests.Request
    req_mod = types.ModuleType("google.auth.transport.requests")
    req_mod.Request = lambda: object()
    monkeypatch.setitem(sys.modules, "google.auth.transport.requests", req_mod)

    # google.oauth2.credentials.Credentials
    cred_mod = types.ModuleType("google.oauth2.credentials")

    class _Credentials:
        @staticmethod
        def from_authorized_user_file(_path, _scopes):
            if state["creds"] is None:
                raise ValueError("no creds configured")
            return state["creds"]

    cred_mod.Credentials = _Credentials
    monkeypatch.setitem(sys.modules, "google.oauth2.credentials", cred_mod)

    # googleapiclient.discovery.build
    disc_mod = types.ModuleType("googleapiclient.discovery")

    def _build(*_a, **_k):
        state["built"] = True
        return "gmail-service"

    disc_mod.build = _build
    monkeypatch.setitem(sys.modules, "googleapiclient.discovery", disc_mod)

    return tmp_path / "token.json", state


def test_token_deleted_when_grant_is_dead(gmail_env):
    token_path, state = gmail_env
    token_path.write_text('{"token": "old"}', encoding="utf-8")
    state["creds"] = _FakeCreds(raises=Exception("invalid_grant: revoked"))

    assert gs.get_gmail_service() is None
    assert not token_path.exists(), "a revoked grant should clear token.json"


def test_token_kept_when_refresh_fails_transiently(gmail_env):
    """
    Regression: any refresh exception used to delete token.json, so losing
    network connectivity destroyed the user's saved OAuth grant.
    """
    token_path, state = gmail_env
    token_path.write_text('{"token": "old"}', encoding="utf-8")
    state["creds"] = _FakeCreds(raises=ConnectionError("network down"))

    assert gs.get_gmail_service() is None
    assert token_path.exists(), "a network blip must not destroy the token"


def test_successful_refresh_persists_new_token(gmail_env):
    token_path, state = gmail_env
    token_path.write_text('{"token": "old"}', encoding="utf-8")
    state["creds"] = _FakeCreds()

    assert gs.get_gmail_service() == "gmail-service"
    assert token_path.read_text(encoding="utf-8") == '{"token": "refreshed"}'


def test_valid_credentials_are_used_without_refreshing(gmail_env):
    token_path, state = gmail_env
    token_path.write_text('{"token": "good"}', encoding="utf-8")
    creds = _FakeCreds(valid=True, expired=False)
    state["creds"] = creds

    assert gs.get_gmail_service() == "gmail-service"
    assert creds.refreshed is False


def test_missing_token_returns_none(gmail_env):
    token_path, _state = gmail_env

    assert not token_path.exists()
    assert gs.get_gmail_service() is None


def test_expired_creds_without_refresh_token_returns_none(gmail_env):
    token_path, state = gmail_env
    token_path.write_text('{"token": "old"}', encoding="utf-8")
    state["creds"] = _FakeCreds(refresh_token=None)

    assert gs.get_gmail_service() is None


def test_credentials_are_loaded_inside_the_lock(gmail_env, monkeypatch):
    """
    Regression: the token was read from disk *before* acquiring _creds_lock,
    so the post-lock "another thread may have refreshed" re-check was reading
    stale in-memory state and could not actually see a concurrent refresh.
    """
    token_path, state = gmail_env
    token_path.write_text('{"token": "old"}', encoding="utf-8")
    state["creds"] = _FakeCreds()

    events = []
    real_lock = gs._creds_lock

    class _TracingLock:
        def __enter__(self):
            events.append("lock")
            return real_lock.__enter__()

        def __exit__(self, *exc):
            events.append("unlock")
            return real_lock.__exit__(*exc)

    monkeypatch.setattr(gs, "_creds_lock", _TracingLock())

    import sys
    cred_mod = sys.modules["google.oauth2.credentials"]
    original = cred_mod.Credentials.from_authorized_user_file

    def _tracking_load(path, scopes):
        events.append("load")
        return original(path, scopes)

    monkeypatch.setattr(cred_mod.Credentials, "from_authorized_user_file",
                        staticmethod(_tracking_load))

    gs.get_gmail_service()

    assert events.index("lock") < events.index("load"), (
        f"token loaded outside the lock: {events}"
    )
