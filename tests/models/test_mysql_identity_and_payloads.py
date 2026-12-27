import pytest

from app.db import Session
from app.events.generated.event_pb2 import AliasCreated, Event, EventContent
from app.models import (
    AbuserData,
    ApiKey,
    ApiToCookieToken,
    Client,
    PartnerUser,
    RedirectUri,
    ResetPasswordCode,
    SyncEvent,
)
from tests.utils import create_new_user, create_partner_linked_user


@pytest.mark.parametrize("variant", ["abc", "Ábc", "Abc "])
def test_client_credentials_and_callbacks_match_exactly(flask_client, variant):
    client = Client.create(
        name="Example",
        oauth_client_id="Abc",
        oauth_client_secret="Abc",
        user_id=create_new_user().id,
        flush=True,
    )
    callback = "https://example.com/"
    uri = RedirectUri.create(client_id=client.id, uri=callback + "Abc", flush=True)

    assert Client.get_by(oauth_client_id="Abc", oauth_client_secret="Abc") is client
    assert Client.get_by(oauth_client_id=variant) is None
    assert Client.get_by(oauth_client_secret=variant) is None
    assert RedirectUri.get_by(client_id=client.id, uri=callback + "Abc") is uri
    assert RedirectUri.get_by(client_id=client.id, uri=callback + variant) is None


def test_partner_ids_differing_only_by_case_stay_distinct(flask_client):
    _, first = create_partner_linked_user()
    first.external_user_id = "Abc"
    second = PartnerUser.create(
        partner_id=first.partner_id,
        user_id=create_new_user().id,
        external_user_id="abc",
        flush=True,
    )
    for user in [first, second]:
        assert (
            PartnerUser.get_by(
                partner_id=user.partner_id, external_user_id=user.external_user_id
            )
            is user
        )


def test_reset_and_cookie_tokens_reject_trailing_spaces(flask_client):
    user = create_new_user()
    key = ApiKey.create(user_id=user.id, flush=True)
    reset = ResetPasswordCode.create(user_id=user.id, code="Abc")
    cookie = ApiToCookieToken.create(user_id=user.id, api_key_id=key.id, flush=True)
    for token in [reset, cookie]:
        assert type(token).get_by(code=token.code) is token
        assert type(token).get_by(code=token.code + " ") is None


def test_sync_event_can_store_a_maximum_length_alias_note(flask_client):
    # The serialized event includes the address and protobuf framing in
    # addition to the note, which can itself occupy 65,535 bytes.
    created = AliasCreated(id=1, email="alias@example.com", note="x" * 65535)
    payload = Event(content=EventContent(alias_created=created)).SerializeToString()
    event = SyncEvent.create(content=payload, flush=True)
    Session.refresh(event)
    assert event.content == payload


def test_large_abuse_archive_round_trip(flask_client):
    payload = bytes(range(256)) * 256
    bundle = AbuserData.create(
        user_id=create_new_user().id, encrypted_bundle=payload, flush=True
    )
    Session.refresh(bundle)
    assert bundle.encrypted_bundle == payload
