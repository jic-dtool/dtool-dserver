"""Identity of the creator of a dataset, through dserver."""

import pytest

import dtoolcore
from dtoolcore.identity import CLAIM_KEYS

from dtool_dserver.errors import (
    DServerAuthenticationError,
    DServerStorageBrokerError,
)

from .conftest import DATASET_URI, FakeResponse, UUID

ORCID_ID = "https://orcid.org/0000-0002-1825-0097"
CLAIM = {
    "creator_scheme": "orcid",
    "creator_id": ORCID_ID,
    "creator_set_at": 1765400000.5,
}
CONFIRMATION = {
    "creator_confirmed_at": 1765486400.0,
    "creator_confirmation_issuer": "https://orcid.org",
    "creator_confirmation_token": "h.p.s",
}
ENCODED_URI = "s3%3A%2F%2Fmy-bucket%2F" + UUID


def frozen(broker, **creator):
    """Make the broker see a frozen dataset on the server."""
    broker._admin_metadata_cache = dict({
        "uuid": UUID, "name": "my-dataset", "type": "dataset",
        "creator_username": "lars", "frozen_at": 1234.5,
    }, **creator)


def capture_api_request(broker, response_json=None, error=None):
    calls = []

    def fake_api_request(method, path, **kwargs):
        calls.append({"method": method, "path": path, **kwargs})
        if error is not None:
            raise error
        return FakeResponse(response_json or {})

    broker._api_request = fake_api_request
    return calls


def test_set_creator_of_dataset_on_dserver(broker):
    frozen(broker)
    calls = capture_api_request(broker, CLAIM)

    broker.update_creator(CLAIM)

    assert calls == [{
        "method": "PUT",
        "path": f"/creators/{ENCODED_URI}",
        # dserver records the time itself.
        "json": {"scheme": "orcid", "id": ORCID_ID},
    }]
    # The admin metadata is read again from the server.
    assert broker._admin_metadata_cache is None


def test_put_creator_through_dtoolcore(broker, monkeypatch):
    """dtoolcore.DataSet.put_creator ends up at dserver."""
    frozen(broker)
    calls = capture_api_request(broker, CLAIM)
    monkeypatch.setattr(
        dtoolcore, "_get_storage_broker", lambda uri, config_path: broker)

    dataset = dtoolcore.DataSet(DATASET_URI, dict(broker._admin_metadata_cache))
    dataset.put_creator("orcid", ORCID_ID)

    assert [c["json"] for c in calls] == [
        {"scheme": "orcid", "id": ORCID_ID}]
    assert dataset.creator["creator_id"] == ORCID_ID


def test_creator_of_proto_dataset_is_kept_for_the_upload(broker, item_file):
    """Before the upload there is nothing on the server to update."""
    broker._admin_metadata_cache = {
        "uuid": UUID, "name": "my-dataset", "type": "protodataset",
        "creator_username": "lars"}
    calls = capture_api_request(
        broker, {"upload_urls": {"readme": "u", "items": {}}})

    broker.update_creator(CLAIM)
    assert calls == []
    assert broker._admin_metadata_cache["creator_id"] == ORCID_ID
    assert broker._admin_metadata_cache["name"] == "my-dataset"

    # Replacing drops what is not given.
    broker.update_creator(dict(CLAIM, **CONFIRMATION))
    broker.update_creator(CLAIM)
    assert "creator_confirmation_token" not in broker._admin_metadata_cache

    broker.put_item(item_file, "data.txt")
    broker._fetch_upload_urls()
    assert calls[0]["json"]["creator"] == CLAIM


def test_upload_sends_confirmed_creator(broker, item_file):
    """Copying a dataset to dserver keeps its confirmation."""
    record = dict(CLAIM, **CONFIRMATION)
    broker._admin_metadata_cache = dict({
        "uuid": UUID, "name": "my-dataset", "type": "dataset",
        "creator_username": "lars", "frozen_at": 1234.5}, **record)
    calls = capture_api_request(
        broker, {"upload_urls": {"readme": "u", "items": {}}})
    broker.put_item(item_file, "data.txt")

    broker._fetch_upload_urls()

    sent = calls[0]["json"]
    assert sent["creator"] == record
    assert sent["creator_username"] == "lars"


def test_upload_without_creator(broker, item_file):
    broker._admin_metadata_cache = {
        "name": "my-dataset", "creator_username": "lars", "frozen_at": 1.0}
    calls = capture_api_request(
        broker, {"upload_urls": {"readme": "u", "items": {}}})
    broker.put_item(item_file, "data.txt")
    broker._fetch_upload_urls()
    assert calls[0]["json"]["creator"] == {}


def test_confirmation_cannot_be_pushed_to_dserver(broker):
    """dserver obtains and verifies confirmations; clients do not set them."""
    frozen(broker, **CLAIM)
    calls = capture_api_request(broker)
    with pytest.raises(DServerStorageBrokerError, match="confirm"):
        broker.update_creator(dict(CLAIM, **CONFIRMATION))
    with pytest.raises(DServerStorageBrokerError, match="removed"):
        broker.update_creator({})
    assert calls == []


def test_only_creator_keys_are_updated(broker):
    frozen(broker)
    calls = capture_api_request(broker)
    with pytest.raises(ValueError):
        broker.update_creator({"name": "hijacked"})
    assert calls == []
    assert set(CLAIM) == set(CLAIM_KEYS)


def test_denied_by_dserver(broker):
    frozen(broker)
    capture_api_request(broker, error=DServerAuthenticationError(
        "Access denied by dserver", status_code=403))
    with pytest.raises(DServerAuthenticationError):
        broker.update_creator(CLAIM)


@pytest.mark.parametrize("method", [None, "server", "provider"])
def test_request_creator_confirmation(broker, method):
    frozen(broker, **CLAIM)
    answer = dict(CLAIM, confirmation_url="https://dserver/auth/confirm")
    calls = capture_api_request(broker, answer)

    assert broker.request_creator_confirmation(method=method) == answer

    assert calls == [{
        "method": "POST",
        "path": f"/creators/{ENCODED_URI}/confirmation",
        "json": {"method": method},
    }]
    assert broker._admin_metadata_cache is None
