"""Authentication with dserver: token lookup, storage, refresh and login.

Tokens are looked up per server, so that several dservers can be used at
once. For a server ``host[:port]``, the first of these is used:

1. ``DSERVER_TOKEN_<host[:port]>`` (environment or dtool config file), as
   stored by ``dtool dserver login``
2. ``DSERVER_TOKEN`` (environment or dtool config file), for all servers
3. ``DSERVER_TOKEN_FILE``, a file containing the token, for all servers

Tokens stored by ``dtool dserver login`` in the dtool config file are
refreshed automatically shortly before they expire, as long as the server's
maximum session age allows. Tokens given via environment variables are
never refreshed or written.
"""

import base64
import json
import logging
import os
import stat
import time
from html.parser import HTMLParser
from urllib.parse import urljoin, urlsplit

import requests
from dtoolcore.utils import (
    get_config_value,
    get_config_value_from_file,
    write_config_value_to_file,
)

from .connection import is_loopback, protocol_key, server_url, url_key
from .errors import (
    DServerAuthenticationError,
    DServerNotLoggedInError,
    DServerStorageBrokerError,
)

logger = logging.getLogger(__name__)

TOKEN_KEY_PREFIX = "DSERVER_TOKEN_"

# Stored tokens are refreshed when they expire within this time.
REFRESH_BEFORE_EXPIRY_SECONDS = 6 * 3600

DEVICE_CODE_GRANT_TYPE = "urn:ietf:params:oauth:grant-type:device_code"

# Timeout for requests to dserver (seconds)
TIMEOUT = 30


def token_key(server):
    """Return the config key of the token for a server (host[:port])."""
    return f"{TOKEN_KEY_PREFIX}{server}"


def _config_path(config_path):
    if config_path is None:
        # Looked up at call time, so that it can be changed (e.g. in tests).
        import dtoolcore.utils
        return dtoolcore.utils.DEFAULT_CONFIG_PATH
    return config_path


def token_claims(token):
    """Return the claims of a JWT without verifying its signature."""
    try:
        payload = token.split(".")[1]
        payload += "=" * (-len(payload) % 4)
        return json.loads(base64.urlsafe_b64decode(payload))
    except (IndexError, ValueError):
        return {}


# --- lookup and storage ------------------------------------------------------

def alias_target(server, config_path=None):
    """Return the dserver host that a server name stands for, or None.

    A web interface's host stands for the dserver it uses, as stored by
    ``dtool dserver login`` (DSERVER_URL_<web interface host>).
    """
    url = get_config_value(url_key(server), config_path=config_path)
    if not url:
        return None
    host = urlsplit(url).netloc
    return host if host and host != server else None


def aliases(server, config_path=None):
    """Return the server names stored as standing for a dserver host."""
    config = _read_config(_config_path(config_path))
    prefix = url_key("")
    return sorted(
        key[len(prefix):] for key, url in config.items()
        if key.startswith(prefix) and key[len(prefix):] != server
        and isinstance(url, str) and urlsplit(url).netloc == server)


def _stored_or_env_token(server, config_path):
    """Return (token, stored) for a server, or (None, False).

    stored tells whether the token was stored by ``dtool dserver login`` in
    the dtool config file (rather than given in the environment).
    """
    token = os.environ.get(token_key(server))
    if token:
        return token, False
    token = get_config_value_from_file(token_key(server),
                                       config_path=config_path)
    if token:
        return refresh_if_expiring(server, token,
                                   config_path=config_path), True
    return None, False


def lookup_token_and_source(server, config_path=None):
    """Return (token, stored) for a server; see lookup_token.

    stored tells whether the token was stored by ``dtool dserver login``, so
    that logging in again replaces it. Tokens given via DSERVER_TOKEN or
    DSERVER_TOKEN_FILE, or in the environment, are not stored.
    """
    config_path = _config_path(config_path)

    token, stored = _stored_or_env_token(server, config_path)
    if token:
        return token, stored

    # The host of a web interface: the token of its dserver.
    target = alias_target(server, config_path=config_path)
    if target:
        token, stored = _stored_or_env_token(target, config_path)
        if token:
            return token, stored

    token = get_config_value("DSERVER_TOKEN", config_path=config_path)
    if token:
        return token, False

    token_file = get_config_value("DSERVER_TOKEN_FILE",
                                  config_path=config_path)
    if token_file and os.path.exists(token_file):
        with open(token_file) as fh:
            return fh.read().strip(), False

    raise DServerNotLoggedInError(
        f"Not logged in to dserver {server}. Run "
        f"'dtool dserver login {server}', or set DSERVER_TOKEN (or "
        f"DSERVER_TOKEN_FILE pointing to a file containing the token) in the "
        f"environment or dtool config file."
    )


def lookup_token(server, config_path=None):
    """Return the token for a server; see module documentation."""
    return lookup_token_and_source(server, config_path=config_path)[0]


def is_known(server, config_path=None):
    """Return whether the user has logged in to a server before.

    That is, a token (possibly expired) or the dserver of a web interface
    is stored for it by ``dtool dserver login``.
    """
    config_path = _config_path(config_path)
    return bool(stored_token(server, config_path=config_path)
                or stored_url(server, config_path=config_path))


def store_token(server, token, config_path=None):
    """Store the token for a server in the dtool config file."""
    write_config_value_to_file(token_key(server), token,
                               config_path=_config_path(config_path))


def stored_token(server, config_path=None):
    """Return the token stored for a server in the dtool config file."""
    return get_config_value_from_file(token_key(server),
                                      config_path=_config_path(config_path))


def _read_config(config_path):
    if not os.path.isfile(config_path):
        return {}
    with open(config_path) as fh:
        return json.load(fh)


def _remove_config_value(key, config_path):
    """Remove a key from the dtool config file; return whether it was set."""
    config = _read_config(config_path)
    if config.pop(key, None) is None:
        return False
    # Write with owner-only permissions from the start: the file holds tokens.
    fd = os.open(config_path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC,
                 stat.S_IRUSR | stat.S_IWUSR)
    with os.fdopen(fd, "w") as fh:
        json.dump(config, fh, sort_keys=True, indent=2)
    os.chmod(config_path, stat.S_IRUSR | stat.S_IWUSR)
    return True


def remove_token(server, config_path=None):
    """Remove a stored token; return whether there was one."""
    return _remove_config_value(token_key(server), _config_path(config_path))


def store_protocol(server, protocol, config_path=None):
    """Remember the protocol of a server in the dtool config file.

    Only a protocol other than the default (https; http for loopback hosts)
    is stored; storing the default removes a stored protocol.
    """
    config_path = _config_path(config_path)
    if protocol == ("http" if is_loopback(server) else "https"):
        _remove_config_value(protocol_key(server), config_path)
    else:
        write_config_value_to_file(protocol_key(server), protocol,
                                   config_path=config_path)


def stored_protocol(server, config_path=None):
    """Return the protocol stored for a server, or None."""
    return get_config_value_from_file(protocol_key(server),
                                      config_path=_config_path(config_path))


def remove_protocol(server, config_path=None):
    """Forget the protocol stored for a server."""
    return _remove_config_value(protocol_key(server),
                                _config_path(config_path))


def store_url(server, url, config_path=None):
    """Remember the dserver API URL of a server name in the config file."""
    write_config_value_to_file(url_key(server), url,
                               config_path=_config_path(config_path))


def stored_url(server, config_path=None):
    """Return the dserver API URL stored for a server name, or None."""
    return get_config_value_from_file(url_key(server),
                                      config_path=_config_path(config_path))


def remove_url(server, config_path=None):
    """Forget the dserver API URL stored for a server name."""
    return _remove_config_value(url_key(server), _config_path(config_path))


def stored_servers(config_path=None):
    """Return the servers with a token in the dtool config file."""
    config = _read_config(_config_path(config_path))
    return sorted(key[len(TOKEN_KEY_PREFIX):] for key in config
                  if key.startswith(TOKEN_KEY_PREFIX) and config[key])


# --- refresh -----------------------------------------------------------------

def refresh_if_expiring(server, token, config_path=None):
    """Refresh a stored token shortly before it expires.

    Returns the new token (and stores it), or the old token if it is not
    about to expire, has already expired, or cannot be refreshed (e.g. the
    server has no refresh endpoint, the session reached its maximum age, or
    the server is unreachable).
    """
    expires_at = token_claims(token).get("exp")
    if expires_at is None:
        return token
    remaining = expires_at - time.time()
    if remaining <= 0 or remaining > REFRESH_BEFORE_EXPIRY_SECONDS:
        return token

    try:
        response = requests.request(
            "POST", f"{server_url(server, config_path)}/auth/oauth2/refresh",
            json={"token": token}, timeout=TIMEOUT)
    except requests.exceptions.RequestException as e:
        logger.debug(f"Could not refresh token for {server}: {e}")
        return token
    if response.status_code != 200:
        logger.debug(f"Token for {server} not refreshed "
                     f"(HTTP {response.status_code}): {response.text}")
        return token

    new_token = response.json().get("token")
    if not new_token:
        return token
    store_token(server, new_token, config_path=config_path)
    logger.info(f"Refreshed token for dserver {server}")
    return new_token


# --- login -------------------------------------------------------------------

def _error_description(response):
    try:
        data = response.json()
    except ValueError:
        return response.text or f"HTTP {response.status_code}"
    return (data.get("error_description") or data.get("message")
            or data.get("msg") or data.get("error")
            or f"HTTP {response.status_code}")


def _request(method, url, **kwargs):
    try:
        return requests.request(method, url, timeout=TIMEOUT, **kwargs)
    except requests.exceptions.RequestException as e:
        from .connection import connection_error
        raise connection_error(url, e)


def is_dserver(url):
    """Return whether url is the base URL of a dserver API."""
    try:
        response = requests.request("GET", f"{url}/config/health",
                                    timeout=TIMEOUT)
        return response.status_code == 200 and \
            "status" in response.json()
    except (requests.exceptions.RequestException, ValueError, TypeError):
        return False


class _DServerMetaParser(HTMLParser):
    """Find <meta name="dserver-url" content="..."> in a web page."""

    def __init__(self):
        super().__init__()
        self.url = None

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        if tag == "meta" and attrs.get("name") == "dserver-url" \
                and self.url is None:
            self.url = attrs.get("content")


def _named_dserver(page_url):
    """Return the dserver URL a web page names and the page's final URL
    (after redirects), or (None, None)."""
    try:
        response = requests.request("GET", page_url, timeout=TIMEOUT)
    except requests.exceptions.RequestException:
        return None, None
    if response.status_code != 200 or \
            "html" not in response.headers.get("Content-Type", ""):
        return None, None
    parser = _DServerMetaParser()
    parser.feed(response.text)
    if not parser.url:
        return None, None
    final_url = getattr(response, "url", None) or page_url
    return urljoin(final_url, parser.url).rstrip("/"), final_url


def locate_dserver(url):
    """Return the base URL of the dserver API at url, and the URL of the
    web page that named it (None if url is the dserver itself).

    url is either the dserver API itself, or (any page of) the web
    interface (dtool-lookup-webapp), whose page names its dserver in
    ``<meta name="dserver-url" content="...">``. Whoever serves that page
    decides where credentials go: see confirmation_reason().
    """
    url = url.rstrip("/")
    if is_dserver(url):
        return url, None
    parts = urlsplit(url)
    root = f"{parts.scheme}://{parts.netloc}"
    for page_url in dict.fromkeys([url, f"{root}/"]):
        api_url, final_url = _named_dserver(page_url)
        if api_url is None:
            continue
        if is_dserver(api_url):
            return api_url, final_url
        raise DServerStorageBrokerError(
            f"The web interface at {url} names {api_url} as its dserver, "
            f"but there is no dserver at {api_url}.")
    # Raise the connection error, if there is one.
    _request("GET", url)
    raise DServerStorageBrokerError(
        f"{url} is neither a dserver nor a dserver web interface.")


def find_dserver(url):
    """Return the base URL of the dserver API at url; see locate_dserver."""
    return locate_dserver(url)[0]


def confirmation_reason(given_url, page_url, api_url):
    """Return why logging in to a dserver named by a web page needs the
    user's confirmation, or None.

    The page decides where the password or token goes. That is no more
    trust than in the web interface itself, which holds the user's token,
    as long as the page comes unaltered from the host the user gave, and
    names a dserver on the same host.
    """
    given = urlsplit(given_url)
    page = urlsplit(page_url)
    api = urlsplit(api_url)
    if page.scheme != "https" and not is_loopback(page.netloc):
        return (f"The page {page_url} was fetched without encryption "
                f"(http) and may have been altered on the way.")
    if page.hostname != given.hostname:
        return (f"{given_url} redirected to {page_url}, a different "
                f"host.")
    if api.hostname != page.hostname:
        return (f"The dserver {api_url} is on a different host than the "
                f"web interface.")
    return None


def available_methods(base_url):
    """Return the login methods a dserver offers ("oauth2", "ldap")."""
    methods = []
    response = _request("GET", f"{base_url}/auth/oauth2/info")
    if response.status_code == 200 and \
            response.json().get("configured", True):
        methods.append("oauth2")
    response = _request("GET", f"{base_url}/auth/ldap/info")
    if response.status_code == 200:
        methods.append("ldap")
    return methods


def device_login(base_url, client_name, notify, open_browser=None):
    """Log in with the OAuth 2.0 device authorization flow (RFC 8628).

    :param base_url: dserver URL (protocol://host[:port])
    :param client_name: name shown to the user when approving
    :param notify: called with (verification URL, user code) to show them
    :param open_browser: called with the verification URL, or None
    :returns: token
    """
    response = _request("POST", f"{base_url}/auth/oauth2/device",
                        json={"client_name": client_name})
    if response.status_code != 200:
        raise DServerAuthenticationError(
            f"Could not start login: {_error_description(response)}")
    device = response.json()

    uri = device.get("verification_uri_complete") or device["verification_uri"]
    notify(uri, device["user_code"])
    if open_browser is not None:
        open_browser(uri)

    interval = device.get("interval", 5)
    deadline = time.monotonic() + device.get("expires_in", 600)
    while True:
        time.sleep(interval)
        if time.monotonic() >= deadline:
            raise DServerAuthenticationError(
                "Login request expired, please try again.")
        response = _request(
            "POST", f"{base_url}/auth/oauth2/device/token",
            json={"grant_type": DEVICE_CODE_GRANT_TYPE,
                  "device_code": device["device_code"]})
        if response.status_code == 200:
            return response.json()["token"]
        try:
            error = response.json().get("error")
        except ValueError:
            error = None
        if error == "authorization_pending":
            continue
        if error == "slow_down":
            interval += 5
            continue
        if error == "access_denied":
            raise DServerAuthenticationError("Login was denied.")
        if error == "expired_token":
            raise DServerAuthenticationError(
                "Login request expired, please try again.")
        raise DServerAuthenticationError(
            f"Login failed: {_error_description(response)}")


def ldap_login(base_url, username, password):
    """Log in with username and password (dserver LDAP token plugin)."""
    response = _request("POST", f"{base_url}/auth/ldap/token",
                        json={"username": username, "password": password})
    if response.status_code != 200 or "token" not in response.json():
        raise DServerAuthenticationError(
            f"Login failed: {_error_description(response)}")
    return response.json()["token"]


def whoami(base_url, token):
    """Return dserver's description of the token's user (GET /me)."""
    response = _request("GET", f"{base_url}/me",
                        headers={"Authorization": f"Bearer {token}"})
    if response.status_code != 200:
        raise DServerAuthenticationError(
            f"dserver rejected the token: {_error_description(response)}")
    return response.json()


__all__ = [
    "DServerAuthenticationError",
    "DServerStorageBrokerError",
    "available_methods",
    "device_login",
    "ldap_login",
    "is_known",
    "lookup_token",
    "lookup_token_and_source",
    "alias_target",
    "aliases",
    "confirmation_reason",
    "find_dserver",
    "locate_dserver",
    "is_dserver",
    "refresh_if_expiring",
    "remove_token",
    "remove_url",
    "store_token",
    "stored_servers",
    "stored_token",
    "stored_url",
    "store_url",
    "token_claims",
    "token_key",
    "whoami",
]
