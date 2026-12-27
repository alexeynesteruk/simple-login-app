from app.api.serializer import get_alias_info_v3
from app.db import Session
from app.models import Alias, Contact, EmailLog
from tests.utils import create_new_user, random_email


def _record_activity(alias):
    contact = Contact.create(
        user_id=alias.user_id,
        alias_id=alias.id,
        website_email=random_email(),
        reply_email=random_email(),
        flush=True,
    )
    return EmailLog.create(
        user_id=alias.user_id, alias_id=alias.id, contact_id=contact.id, commit=True
    )


def test_removing_failed_delivery_restores_previous_activity(flask_client):
    user = create_new_user()
    alias = Alias.create_new_random(user)
    previous = _record_activity(alias)
    other = _record_activity(Alias.create_new_random(user))
    failed = _record_activity(alias)

    EmailLog.delete(failed.id, commit=True)

    info = get_alias_info_v3(user, alias.id)
    assert info.latest_email_log.id == previous.id
    assert info.latest_contact.id == previous.contact_id
    assert alias.last_email_log_id == previous.id
    assert other.alias.last_email_log_id == other.id

    EmailLog.delete(previous.id)
    Session.commit()
    assert alias.last_email_log_id is None
    assert get_alias_info_v3(user, alias.id).latest_email_log is None


def test_failed_delivery_cannot_overwrite_newer_activity(flask_client):
    alias = Alias.create_new_random(create_new_user())
    failed = _record_activity(alias)
    newer = _record_activity(alias)
    EmailLog.delete(failed.id, commit=True)
    assert alias.last_email_log_id == newer.id
