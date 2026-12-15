Changelog
=========

Unreleased
----------

Signatures of datasets (``dtoolcore.signature``), through dserver.

* The signatures of a ``dserver://`` dataset are read from dserver
  (``GET /signatures/<uri>``), which lists the signatures it verified:
  ``dtoolcore.DataSet.list_signature_names``, ``get_signature``,
  ``verify_signature`` and ``dtoolcore.SignedDataSet`` work.
* Adding a signature (``dtoolcore.DataSet.put_signature``) goes through
  dserver (``POST /signatures/<uri>``), which verifies it and updates the
  dataset in storage and its index.
* Signatures survive copying a dataset to dserver: they are handed to
  dserver after the upload. A signature dserver refuses is left out with a
  warning; the upload does not fail.
* ``DServerStorageBroker.request_signature`` asks dserver for a signature of
  the logged-in user (``POST /signatures/<uri>/request``). The identity
  provider signs, in a web browser, or dserver vouches for the login.
* The creator a dataset names (``dtoolcore.ProtoDataSet.put_creator``) is
  sent along when uploading.
* dserver signs an uploaded dataset for the user if the dataset names the
  identity they logged in with as its creator. The user is told when this
  happened (printed by the ``dtool`` command line, logged otherwise).
* The reason dserver gives for refusing a request is reported, e.g.
  "The signature is for different content", instead of the HTTP status
  alone.
* New optional extra ``identity`` (dtool-identity-oidc).

Fixes:

* A dataset copied to dserver keeps the time it was created at: ``created_at``
  is sent along when uploading (needs a dserver-signed-url-plugin that takes
  it; older ones set the time of the upload).

0.3.0 (2026-12-10)
------------------

Log in automatically when a command needs it, and edit the README of a
``dserver://`` dataset with ``dtool readme edit``.

Command line

* Commands log in on their own: without a login, or when the login has
  expired (after the dserver's maximum session length), dtool runs the
  login of ``dtool dserver login`` and carries on with the command. For a
  dserver you have logged in to before, the login starts right away.
  Messages go to stderr, so the output of e.g. ``dtool ls`` stays clean.
* This happens only with a user at a terminal (stdin and stderr), never in
  scripts or jobs, and at most once per dserver and command. Tokens given in
  the environment (``DSERVER_TOKEN``, ``DSERVER_TOKEN_FILE``,
  ``DSERVER_TOKEN_<server>``) are never replaced by a login.
  ``DSERVER_AUTO_LOGIN=false`` (environment or dtool config file) switches
  it off.

Fixes

* ``dtool readme edit`` and ``dtool readme write`` update the README of a
  ``dserver://`` dataset, through dserver (``PUT /readmes/<uri>``, which
  needs register permission). Before, the new README was silently
  discarded.
* An expired or missing login, denied access or an unreachable dserver is
  reported as such, e.g. "Authentication failed (Token has expired)",
  instead of "URI is not a dataset".

Security

* A ``dserver://`` URI with a host you have not logged in to still never
  makes dtool contact that host to log in on its own: dtool asks first
  ("Log in to dserver <host>?", default no), so that a URI someone sends
  you cannot start a login against a host they control.

API

* ``DServerNotLoggedInError`` (a ``DServerAuthenticationError``) when there
  is no token for a dserver. ``DServerAuthenticationError.status_code`` is
  401 for a rejected token, 403 for denied access.
* ``DServerStorageBroker.has_admin_metadata()`` returns False only for a
  dataset dserver does not know, and raises other errors.
* ``auth.lookup_token_and_source()`` and ``auth.is_known()``;
  ``cli.do_login()`` logs in as ``dtool dserver login`` does.

0.2.0 (2026-11-26)
------------------

Use the address of the dserver web interface, as copied from the browser,
for logging in and in ``dserver://`` URIs.

Command line

* ``dtool dserver login`` accepts the address of the web interface, e.g.
  ``dtool dserver login https://dtool.example.org``. dtool reads the dserver
  the web interface uses from its page (dtool-lookup-webapp names it there)
  and logs in to that dserver.
* The login is stored for the dserver, and the web interface's host stands
  for it: ``dserver://`` URIs with either host work. ``dtool dserver status``
  lists these aliases; logging out of either logs out of the dserver.
* ``dtool ls dserver://<server>/`` lists the datasets of all storage
  locations you can search. Copying to ``dserver://<server>/`` fails with
  the storage locations to choose from.

Security

* The web interface's page decides where your password or token goes, so
  dtool asks before logging in if the dserver is on another host than the
  web interface, the page redirected to another host, or it was fetched over
  plain http (except on localhost). ``--yes`` skips the question.
* Only an explicit ``dtool dserver login`` makes a web interface's host
  stand for a dserver: a ``dserver://`` URI never makes dtool look one up.

Configuration

* dservers served under a path (e.g. ``https://example.org/dserver``) work:
  ``DSERVER_URL_<host[:port]>`` in the dtool config file, stored by
  ``dtool dserver login``, is the dserver's address for
  ``dserver://<host[:port]>/...`` URIs.

Fixes

* Clearer errors: a rejected token asks to log in again, missing permissions
  are reported as such, and listing reports errors like all other
  operations (no raw HTTP errors).

0.1.0 (2026-11-24)
------------------

Initial release: a dtool storage broker for ``dserver://`` URIs, which reads
and writes datasets through signed URLs issued by dserver, without
credentials for the storage backend (S3, Azure, ...).

Command line

* ``dtool dserver login | logout | status``. OAuth2 dservers use the device
  authorization flow: approve a short code in the dserver web interface, on
  this or any other machine (``--no-browser`` over SSH). LDAP dservers prompt
  for username and password. The token is checked with dserver before it is
  stored.
* Tokens are stored per dserver in the dtool config file (owner-only
  permissions), so several dservers can be used at once, and refreshed
  automatically while in use, up to the dserver's maximum session age.

Configuration (nothing needs to be configured after logging in)

* Token lookup per dserver ``host[:port]``: ``DSERVER_TOKEN_<host[:port]>``
  (stored by ``dtool dserver login``), then ``DSERVER_TOKEN``, then
  ``DSERVER_TOKEN_FILE``, each from the environment or the dtool config file.
  Tokens from environment variables are never refreshed or written.
* dserver is contacted over https, as every request carries the user's
  token; http only for loopback hosts (``localhost``, ``127.0.0.1``,
  ``::1``). ``dtool dserver login http://<server>`` remembers plain http for
  that server (``DSERVER_PROTOCOL_<host[:port]>``, warning that credentials
  are sent unencrypted); ``login https://<server>`` and ``logout`` forget it.
  ``DSERVER_PROTOCOL`` sets the protocol for all dservers; invalid values are
  rejected. A failed https connection suggests logging in over http.
* ``DSERVER_CACHE_DIR``: cache directory for downloaded items (environment
  or dtool config file).

Documentation

* README: "Getting started" for users (install, log in, copy), setup of a
  dserver for command-line logins for administrators, and optional settings.

Requirements and packaging

* Python 3.10 or later; ``dtoolcore>=3.20.0``, ``click``, ``requests``. The
  ``dtool dserver`` commands need ``dtool-cli>=0.7.2`` (e.g. ``dtool>=3.28``).
* Built with ``hatchling`` and ``hatch-vcs``; the version is derived from git
  tags.

Tests and CI

* Unit tests on Python 3.10-3.14.
* End-to-end tests against a running dserver with S3 (SeaweedFS) storage:
  upload, read, list and download through signed URLs.
* End-to-end tests of the command line with real logins: browser login at a
  mock OAuth2 provider approving ``dtool dserver login``, LDAP login against
  OpenLDAP (with user creation on first login), automatic token refresh, and
  ``dtool cp`` up and down compared with ``dtool diff --full``, README, tags
  and annotations.
* Code coverage of unit and end-to-end tests combined (including the
  ``dtool`` commands run as subprocesses), at least 85 % required; reported
  on pull requests and as a badge.
