"""Signatures of a dataset and the creator it names, through dserver."""

import logging

import pytest
import requests

import dtoolcore
from dtoolcore.signature import (
    CREATOR_KEYS,
    signature_name,
    signature_record,
    statement,
)

import dtool_dserver.storagebroker as sbmod
from dtool_dserver.errors import (
    DServerAuthenticationError,
    DServerDatasetNotFoundError,
    DServerStorageBrokerError,
)

from .conftest import DATASET_URI, SERVER, FakeResponse, UUID, make_manifest

ORCID_ID = "https://orcid.org/0000-0002-1825-0097"
CREATOR = {"creator_scheme": "orcid", "creator_id": ORCID_ID}
ENCODED_URI = "s3%3A%2F%2Fmy-bucket%2F" + UUID
BACKEND_URI = "s3://my-bucket/" + UUID

_, MANIFEST = make_manifest("data.txt")
STATEMENT = statement(UUID, MANIFEST, "orcid", ORCID_ID, readme="---\n")
RECORD = signature_record(STATEMENT, "https://orcid.org", "h.p.s")
NAME = signature_name(RECORD["token"])
OTHER_RECORD = signature_record(STATEMENT, "https://dserver.example", "h.p.t")
OTHER_NAME = signature_name(OTHER_RECORD["token"])


def listed(name, record):
    """A signature as dserver lists it."""
    return {
        "name": name,
        "role": record["statement"]["role"],
        "scheme": record["statement"]["scheme"],
        "subject": record["statement"]["subject"],
        "issuer": record["issuer"],
        "signed_at": 1765486400.0,
        "readme_changed": False,
        "statement": record["statement"],
        "token": record["token"],
    }


def signatures_answer(*records):
    return {
        "uri": BACKEND_URI, "uuid": UUID,
        "creator_scheme": "orcid", "creator_id": ORCID_ID,
        "signatures": [listed(signature_name(r["token"]), r)
                       for r in records],
    }


def admin_metadata(type="dataset", **extra):
    return dict({
        "uuid": UUID, "name": "my-dataset", "type": type,
        "creator_username": "lars", "frozen_at": 1234.5,
    }, **extra)


def capture_api_request(broker, answers=None, errors=None):
    """Answer API requests by (method, path); record them.

    :param answers: (method, path) -> JSON of the response
    :param errors: (method, path) -> exception to raise
    """
    calls = []

    def fake_api_request(method, path, **kwargs):
        calls.append({"method": method, "path": path, **kwargs})
        if (method, path) in (errors or {}):
            raise errors[(method, path)]
        return FakeResponse((answers or {}).get((method, path), {}))

    broker._api_request = fake_api_request
    return calls


GET = ("GET", f"/signatures/{ENCODED_URI}")
POST = ("POST", f"/signatures/{ENCODED_URI}")
REQUEST = ("POST", f"/signatures/{ENCODED_URI}/request")
UPLOAD = ("POST", "/signed-urls/upload/s3%3A%2F%2Fmy-bucket")
UPLOAD_COMPLETE = ("POST", "/signed-urls/upload-complete")


def requests_made(calls):
    return [(c["method"], c["path"]) for c in calls]


# === Named creator ===

def test_upload_sends_named_creator(broker, item_file):
    broker._admin_metadata_cache = admin_metadata(**CREATOR)
    calls = capture_api_request(
        broker, {UPLOAD: {"upload_urls": {"readme": "u", "items": {}}}})
    broker.put_item(item_file, "data.txt")

    broker._fetch_upload_urls()

    sent = calls[0]["json"]
    assert sent["creator"] == CREATOR
    assert set(sent["creator"]) == set(CREATOR_KEYS)
    assert sent["creator_username"] == "lars"


@pytest.mark.parametrize("creator", [
    {},
    {"creator_scheme": "orcid"},
    {"creator_id": ORCID_ID},
    {"creator_scheme": "orcid", "creator_id": None},
])
def test_upload_without_named_creator(broker, item_file, creator):
    broker._admin_metadata_cache = admin_metadata(**creator)
    calls = capture_api_request(
        broker, {UPLOAD: {"upload_urls": {"readme": "u", "items": {}}}})
    broker.put_item(item_file, "data.txt")

    broker._fetch_upload_urls()

    assert "creator" not in calls[0]["json"]


# === Reading signatures ===

def test_list_and_get_signatures(broker):
    calls = capture_api_request(
        broker, {GET: signatures_answer(RECORD, OTHER_RECORD)})

    assert sorted(broker.list_signature_names()) == sorted([NAME, OTHER_NAME])
    # The record is what is stored with the dataset, not dserver's summary.
    assert broker.get_signature(NAME) == RECORD
    assert broker.get_signature(OTHER_NAME) == OTHER_RECORD
    # One request serves them all.
    assert requests_made(calls) == [GET]


def test_dataset_without_signatures(broker):
    capture_api_request(broker, {GET: signatures_answer()})
    assert broker.list_signature_names() == []
    with pytest.raises(KeyError):
        broker.get_signature(NAME)


def test_signatures_through_dtoolcore(broker, monkeypatch):
    broker._admin_metadata_cache = admin_metadata(**CREATOR)
    broker._manifest_cache = MANIFEST
    capture_api_request(broker, {GET: signatures_answer(RECORD)})
    monkeypatch.setattr(
        dtoolcore, "_get_storage_broker", lambda uri, config_path: broker)

    dataset = dtoolcore.DataSet(DATASET_URI, admin_metadata(**CREATOR))

    assert dataset.creator == CREATOR
    assert dataset.list_signature_names() == [NAME]
    assert dataset.get_signature(NAME) == RECORD


def test_signatures_of_unknown_dataset(broker):
    capture_api_request(broker, errors={
        GET: DServerDatasetNotFoundError("Dataset not found on dserver")})
    with pytest.raises(DServerDatasetNotFoundError):
        broker.list_signature_names()


# === Adding a signature to a dataset on dserver ===

def test_put_signature_posts_record(broker):
    broker._admin_metadata_cache = admin_metadata()
    calls = capture_api_request(broker, {
        GET: signatures_answer(), POST: listed(NAME, RECORD)})

    broker.put_signature(NAME, RECORD)

    assert requests_made(calls) == [GET, POST]
    assert calls[1]["json"] == RECORD

    # The signatures are read again from dserver.
    calls = capture_api_request(broker, {GET: signatures_answer(RECORD)})
    assert broker.list_signature_names() == [NAME]
    assert requests_made(calls) == [GET]


def test_put_signature_through_dtoolcore(broker, monkeypatch):
    broker._admin_metadata_cache = admin_metadata()
    broker._manifest_cache = MANIFEST
    calls = capture_api_request(broker, {GET: signatures_answer()})
    monkeypatch.setattr(
        dtoolcore, "_get_storage_broker", lambda uri, config_path: broker)

    dataset = dtoolcore.DataSet(DATASET_URI, admin_metadata())
    name = dataset.put_signature(STATEMENT, "https://orcid.org", "h.p.s")

    assert name == NAME
    assert [c["json"] for c in calls if c["method"] == "POST"] == [RECORD]


def test_put_signature_is_written_once(broker):
    calls = capture_api_request(broker, {GET: signatures_answer(RECORD)})

    # Storing the stored record again does nothing.
    broker.put_signature(NAME, RECORD)
    with pytest.raises(ValueError, match="Another signature"):
        broker.put_signature(NAME, OTHER_RECORD)

    assert requests_made(calls) == [GET]


def test_put_signature_reports_reason_of_refusal(broker, monkeypatch):
    """dserver verifies the signature and says why it refuses it."""
    monkeypatch.setattr(sbmod, "_server_url", lambda s, config_path=None: "u")

    class Refusal(FakeResponse):
        status_code = 400

        def raise_for_status(self):
            raise requests.exceptions.HTTPError(
                "400 Client Error", response=self)

    def fake_request(method, url, **kwargs):
        if method == "GET":
            return FakeResponse(signatures_answer())
        return Refusal({"message": "The signature is for different content"})

    monkeypatch.setattr(sbmod.requests, "request", fake_request)

    with pytest.raises(DServerStorageBrokerError) as excinfo:
        broker.put_signature(NAME, RECORD)
    assert str(excinfo.value) == (
        f"Request refused by dserver {SERVER}: "
        "The signature is for different content")


def test_put_signature_denied_by_dserver(broker):
    capture_api_request(
        broker, {GET: signatures_answer()},
        errors={POST: DServerAuthenticationError(
            "Access denied by dserver", status_code=403)})
    with pytest.raises(DServerAuthenticationError):
        broker.put_signature(NAME, RECORD)


def test_put_signature_needs_dataset_uri(monkeypatch):
    monkeypatch.setenv("DSERVER_TOKEN", "test-token")
    broker = sbmod.DServerStorageBroker(f"dserver://{SERVER}/s3/my-bucket")
    with pytest.raises(ValueError):
        broker.put_signature(NAME, RECORD)
    with pytest.raises(ValueError):
        broker.request_signature()


# === Signatures of a dataset that is being uploaded ===

@pytest.fixture
def staged_broker(broker, item_file):
    """Broker of a proto dataset, as dtoolcore.copy fills it."""
    broker.put_admin_metadata(admin_metadata("protodataset", **CREATOR))
    broker.put_item(item_file, "data.txt")
    return broker


def freeze(broker, monkeypatch):
    """What dtoolcore's freeze does with the broker."""
    monkeypatch.setattr(
        sbmod.requests, "put", lambda *args, **kwargs: FakeResponse())
    broker.put_manifest(MANIFEST)
    broker.put_admin_metadata(admin_metadata(**CREATOR))
    broker.post_freeze_hook()


def test_signatures_are_staged_until_the_upload(staged_broker, monkeypatch):
    calls = capture_api_request(staged_broker, {
        UPLOAD: {"upload_urls": {"readme": "u", "items": {}}}})

    staged_broker.put_signature(NAME, RECORD)
    staged_broker.put_signature(OTHER_NAME, OTHER_RECORD)
    # Written once, also before the upload.
    staged_broker.put_signature(NAME, RECORD)
    with pytest.raises(ValueError, match="Another signature"):
        staged_broker.put_signature(NAME, OTHER_RECORD)

    # There is nothing on the server yet.
    assert calls == []
    assert staged_broker.list_signature_names() == [NAME, OTHER_NAME]
    assert staged_broker.get_signature(NAME) == RECORD

    freeze(staged_broker, monkeypatch)

    # dserver gets the signatures once it holds the dataset.
    assert requests_made(calls) == [UPLOAD, UPLOAD_COMPLETE, POST, POST]
    assert [c["json"] for c in calls[2:]] == [RECORD, OTHER_RECORD]
    assert "signatures" not in calls[0]["json"]
    assert staged_broker._pending_signatures == {}

    # From now on dserver is asked.
    staged_broker.list_signature_names()
    assert requests_made(calls)[-1] == GET


def test_upload_without_signatures(staged_broker, monkeypatch):
    calls = capture_api_request(staged_broker, {
        UPLOAD: {"upload_urls": {"readme": "u", "items": {}}}})
    freeze(staged_broker, monkeypatch)
    assert requests_made(calls) == [UPLOAD, UPLOAD_COMPLETE]


def test_refused_signature_does_not_fail_the_upload(
        staged_broker, monkeypatch, caplog):
    calls = capture_api_request(
        staged_broker,
        {UPLOAD: {"upload_urls": {"readme": "u", "items": {}}}},
        errors={POST: DServerStorageBrokerError(
            f"Request refused by dserver {SERVER}: "
            "No key to verify the signature")})
    staged_broker.put_signature(NAME, RECORD)
    staged_broker.put_signature(OTHER_NAME, OTHER_RECORD)

    with caplog.at_level(logging.WARNING, logger=sbmod.logger.name):
        freeze(staged_broker, monkeypatch)

    # Every signature was tried.
    assert requests_made(calls) == [UPLOAD, UPLOAD_COMPLETE, POST, POST]
    warnings = [r.getMessage() for r in caplog.records
                if r.levelno == logging.WARNING]
    assert len(warnings) == 2
    assert NAME in warnings[0]
    assert "No key to verify the signature" in warnings[0]


def test_copy_hands_signatures_to_dserver(tmp_path, monkeypatch):
    """dtoolcore.copy of a signed dataset to dserver."""
    monkeypatch.setenv("DSERVER_TOKEN", "test-token")
    (tmp_path / "data.txt").write_text("item content")
    (tmp_path / "datasets").mkdir()
    proto = dtoolcore.create_proto_dataset(
        name="my-dataset", base_uri=str(tmp_path / "datasets"),
        readme_content="---\n", creator_username="lars")
    proto.put_creator("orcid", ORCID_ID)
    proto.put_item(str(tmp_path / "data.txt"), "data.txt")
    proto.freeze()
    src = dtoolcore.DataSet.from_uri(proto.uri)
    signed = src.signature_statement("orcid", ORCID_ID)
    name = src.put_signature(signed, "https://orcid.org", "h.p.s")
    record = src.get_signature(name)

    encoded = "s3%3A%2F%2Fmy-bucket%2F" + src.uuid
    calls = []

    def fake_api_request(server, method, path, config_path=None, **kwargs):
        calls.append({"method": method, "path": path, **kwargs})
        if path.startswith("/signed-urls/dataset/"):
            # Nothing at the destination yet.
            raise DServerDatasetNotFoundError("Dataset not found on dserver")
        if path.startswith("/signed-urls/upload/"):
            return FakeResponse({"upload_urls": {
                "readme": "https://storage/readme",
                "items": {i: {"url": "https://storage/" + i}
                          for i in src.identifiers}}})
        return FakeResponse({})

    monkeypatch.setattr(sbmod, "_api_request", fake_api_request)
    monkeypatch.setattr(
        sbmod.requests, "put", lambda *args, **kwargs: FakeResponse())

    dest_uri = dtoolcore.copy(src.uri, f"dserver://{SERVER}/s3/my-bucket")

    assert dest_uri == f"dserver://{SERVER}/s3/my-bucket/{src.uuid}"
    made = requests_made(calls)
    upload = made.index(UPLOAD)
    assert calls[upload]["json"]["creator"] == CREATOR
    assert made[upload:] == [
        UPLOAD, UPLOAD_COMPLETE, ("POST", f"/signatures/{encoded}")]
    assert calls[-1]["json"] == record


# === Asking dserver for a signature ===

@pytest.mark.parametrize("method", [None, "server", "provider"])
def test_request_signature(broker, method):
    """200: dserver signed; 202: the identity provider is to sign."""
    answer = {"signing_url": None, "signature": listed(NAME, RECORD)}
    if method == "provider":
        answer = {"signing_url": "https://dserver/auth/sign",
                  "signature": None}
    calls = capture_api_request(broker, {REQUEST: answer})

    assert broker.request_signature(method=method) == answer

    assert calls == [{
        "method": "POST",
        "path": f"/signatures/{ENCODED_URI}/request",
        "json": {"method": method, "role": "creator"},
    }]


def test_request_signature_with_return_url(broker):
    calls = capture_api_request(broker, {REQUEST: {
        "signing_url": "https://dserver/auth/sign", "signature": None}})

    broker.request_signature(
        method="provider", return_url="https://webapp/datasets/1")

    assert calls[0]["json"] == {
        "method": "provider", "role": "creator",
        "return_url": "https://webapp/datasets/1"}


def test_request_signature_refreshes_signatures(broker):
    capture_api_request(broker, {GET: signatures_answer()})
    assert broker.list_signature_names() == []

    calls = capture_api_request(broker, {
        REQUEST: {"signing_url": None, "signature": listed(NAME, RECORD)},
        GET: signatures_answer(RECORD)})
    broker.request_signature(method="server")

    assert broker.list_signature_names() == [NAME]
    assert requests_made(calls) == [REQUEST, GET]


def test_request_signature_denied_by_dserver(broker):
    """E.g. the user is not the creator the dataset names."""
    capture_api_request(broker, errors={REQUEST: DServerAuthenticationError(
        "Access denied by dserver", status_code=403)})
    with pytest.raises(DServerAuthenticationError):
        broker.request_signature()
