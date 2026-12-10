"""Automatic login, dataset existence checks and README updates."""

import json
from urllib.parse import quote

import click
import pytest

from dtool_dserver import auth, cli, storagebroker
from dtool_dserver.errors import (
    DServerAuthenticationError,
    DServerNotLoggedInError,
)
from dtool_dserver.storagebroker import DServerStorageBroker

from .test_auth import (  # NOQA
    SERVER,
    FakeResponse,
    FakeServer,
    config_path,
    make_token,
)

UUID = "1b9ab8f7-3c94-4fd1-9a52-2e0e3cf7e3a0"
BACKEND_URI = f"s3://bucket/{UUID}"
DATASET_URI = f"dserver://{SERVER}/s3/bucket/{UUID}"
SIGNED_URLS = f"/signed-urls/dataset/{quote(BACKEND_URI, safe='')}"
README_PATH = f"/readmes/{quote(BACKEND_URI, safe='')}"
ADMIN_METADATA = {"uuid": UUID, "name": "ds", "type": "dataset"}


@pytest.fixture(autouse=True)
def fresh_attempts(monkeypatch):
    """Every test may log in once per server again."""
    monkeypatch.setattr(storagebroker, "_auto_login_tried", set())


@pytest.fixture
def server(monkeypatch):
    return FakeServer(monkeypatch)


def _bearer(kwargs):
    return kwargs["headers"]["Authorization"][len("Bearer "):]


def _accept_only(token):
    """Signed URL route: 200 for token, 401 (expired) for others."""
    def handler(kwargs):
        if _bearer(kwargs) == token:
            return FakeResponse(200, {"admin_metadata_url": f"{SERVER}/a"})
        return FakeResponse(401, {"msg": "Token has expired"})
    return handler


@pytest.fixture
def logins(monkeypatch):
    """Interactive terminal; do_login stores a fresh token and records."""
    calls = []
    new_token = make_token("alice")

    def do_login(server, **kwargs):
        calls.append(server)
        auth.store_token(server, new_token,
                         config_path=kwargs.get("config_path"))

    monkeypatch.setattr(cli, "_interactive", lambda *args: True)
    monkeypatch.setattr(cli, "do_login", do_login)
    return calls, new_token


def _admin_metadata_get(monkeypatch):
    """Serve admin metadata from the signed URL (plain requests.get)."""
    monkeypatch.setattr(storagebroker.requests, "get",
                        lambda url, **kw: FakeResponse(200, ADMIN_METADATA))


# --- has_admin_metadata ------------------------------------------------------

def test_unknown_dataset_is_not_a_dataset(config_path, server):  # NOQA
    auth.store_token(SERVER, make_token())
    server.route("GET", SIGNED_URLS, FakeResponse(404, {"message": "nope"}))
    assert DServerStorageBroker(DATASET_URI).has_admin_metadata() is False


def test_rejected_token_is_reported_not_hidden(config_path, server):  # NOQA
    auth.store_token(SERVER, make_token())
    server.route("GET", SIGNED_URLS,
                 FakeResponse(401, {"msg": "Token has expired"}))
    with pytest.raises(DServerAuthenticationError, match="Token has expired"):
        DServerStorageBroker(DATASET_URI).has_admin_metadata()


def test_auth_error_shown_by_command_line(config_path, server):  # NOQA
    """In the dtool command line, the message shows instead of
    'URI is not a dataset'."""
    auth.store_token(SERVER, make_token())
    server.route("GET", SIGNED_URLS, FakeResponse(403, {"message": "no"}))
    with click.Context(click.Command("dtool")):
        with pytest.raises(click.ClickException, match="Access denied"):
            DServerStorageBroker(DATASET_URI).has_admin_metadata()


# --- update_readme -----------------------------------------------------------

def test_update_readme_through_dserver(config_path, server):  # NOQA
    auth.store_token(SERVER, make_token())
    server.route("PUT", README_PATH,
                 lambda kwargs: FakeResponse(200, kwargs["json"]))
    broker = DServerStorageBroker(DATASET_URI)

    broker.update_readme("description: new\n")

    method, path, kwargs = server.calls[-1]
    assert (method, path) == ("PUT", README_PATH)
    assert kwargs["json"] == {"readme": "description: new\n"}
    assert broker.get_readme_content() == "description: new\n"


def test_update_readme_without_permission(config_path, server):  # NOQA
    auth.store_token(SERVER, make_token())
    server.route("PUT", README_PATH, FakeResponse(403, {"message": "no"}))
    with pytest.raises(DServerAuthenticationError, match="Access denied"):
        DServerStorageBroker(DATASET_URI).update_readme("a: 1\n")


# --- automatic login ---------------------------------------------------------

def test_expired_login_renewed(config_path, server, logins,  # NOQA
                               monkeypatch):
    calls, new_token = logins
    auth.store_token(SERVER, make_token("alice", expires_in=-60))
    server.route("GET", SIGNED_URLS, _accept_only(new_token))
    _admin_metadata_get(monkeypatch)
    monkeypatch.setattr(click, "confirm", pytest.fail)  # known: no question

    assert DServerStorageBroker(DATASET_URI).has_admin_metadata() is True
    assert calls == [SERVER]
    assert auth.stored_token(SERVER) == new_token


def test_unknown_server_asks_first(config_path, server, logins,  # NOQA
                                   monkeypatch):
    calls, new_token = logins
    server.route("GET", SIGNED_URLS, _accept_only(new_token))
    _admin_metadata_get(monkeypatch)
    questions = []
    monkeypatch.setattr(click, "confirm",
                        lambda text, **kw: questions.append(text) or True)

    assert DServerStorageBroker(DATASET_URI).has_admin_metadata() is True
    assert questions == [f"Log in to dserver {SERVER}?"]
    assert calls == [SERVER]


def test_unknown_server_declined(config_path, server, logins,  # NOQA
                                 monkeypatch):
    calls, _ = logins
    monkeypatch.setattr(click, "confirm", lambda text, **kw: False)
    with pytest.raises(DServerAuthenticationError, match="cancelled"):
        DServerStorageBroker(DATASET_URI).get_admin_metadata()
    assert calls == []
    assert server.calls == []  # the host was never contacted


def test_no_login_without_terminal(config_path, server,  # NOQA
                                   monkeypatch):
    monkeypatch.setattr(cli, "_interactive", lambda *args: False)
    monkeypatch.setattr(cli, "do_login", pytest.fail)
    auth.store_token(SERVER, make_token(expires_in=-60))
    server.route("GET", SIGNED_URLS,
                 FakeResponse(401, {"msg": "Token has expired"}))
    with pytest.raises(DServerAuthenticationError,
                       match="dtool dserver login"):
        DServerStorageBroker(DATASET_URI).get_admin_metadata()


def test_no_login_for_token_from_environment(config_path, server,  # NOQA
                                             logins, monkeypatch):
    """A login would not replace a token given in the environment."""
    calls, _ = logins
    monkeypatch.setenv("DSERVER_TOKEN", make_token(expires_in=-60))
    server.route("GET", SIGNED_URLS,
                 FakeResponse(401, {"msg": "Token has expired"}))
    with pytest.raises(DServerAuthenticationError):
        DServerStorageBroker(DATASET_URI).get_admin_metadata()
    assert calls == []


def test_login_tried_once_per_server(config_path, server, logins,  # NOQA
                                     monkeypatch):
    """A token dserver rejects even after logging in: no second login."""
    calls, _ = logins
    auth.store_token(SERVER, make_token(expires_in=-60))
    server.route("GET", SIGNED_URLS, FakeResponse(401, {"msg": "Bad token"}))
    for _ in range(2):
        with pytest.raises(DServerAuthenticationError):
            DServerStorageBroker(DATASET_URI).get_admin_metadata()
    assert calls == [SERVER]


def test_not_logged_in_error(config_path):  # NOQA
    with pytest.raises(DServerNotLoggedInError):
        auth.lookup_token(SERVER)


@pytest.mark.parametrize("value", ["false", "0", "no", "off", "False"])
def test_auto_login_switched_off(config_path, monkeypatch, value):  # NOQA
    monkeypatch.setenv("DSERVER_AUTO_LOGIN", value)
    assert cli._interactive() is False


def test_auto_login_switched_off_in_config(config_path):  # NOQA
    with open(config_path, "w") as fh:
        json.dump({"DSERVER_AUTO_LOGIN": "false"}, fh)
    assert cli._interactive() is False
