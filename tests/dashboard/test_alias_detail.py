import pytest
from flask import url_for

from app.alias_audit_log_utils import AliasAuditLogAction
from app.db import Session
from app.models import (
    Alias,
    AliasAuditLog,
    AliasDeleteReason,
    DeletedAlias,
    Mailbox,
    UserAliasDeleteAction,
)
from tests.utils import create_new_user, login, random_email


@pytest.mark.parametrize("preference", list(UserAliasDeleteAction))
def test_detail_delete_respects_user_preference(flask_client, preference):
    user = login(flask_client, create_new_user(alias_delete_action=preference))
    alias = Alias.create_new_random(user)
    Session.commit()
    alias_id, email = alias.id, alias.email

    response = flask_client.post(
        url_for("dashboard.aliases", alias_id=alias_id),
        data={"form-name": "delete-alias"},
    )

    assert response.status_code == 302
    assert response.location.endswith("/dashboard/")
    if preference == UserAliasDeleteAction.MoveToTrash:
        alias = Alias.get(alias_id)
        assert alias.is_trashed()
        assert not alias.enabled
        assert alias.delete_reason == AliasDeleteReason.ManualAction
    else:
        assert Alias.get(alias_id) is None
        assert DeletedAlias.get_by(email=email).reason == AliasDeleteReason.ManualAction


def test_detail_disable_records_audit_log(flask_client):
    user = login(flask_client)
    alias = Alias.create_new_random(user)
    Session.commit()

    response = flask_client.post(
        url_for("dashboard.aliases", alias_id=alias.id),
        data={"form-name": "disable-alias"},
    )

    assert response.status_code == 302
    Session.refresh(alias)
    assert not alias.enabled
    assert not alias.is_trashed()
    assert AliasAuditLog.get_by(
        alias_id=alias.id, action=AliasAuditLogAction.ChangeAliasStatus.value
    )


def test_detail_mailboxes_exclude_admin_disabled_destinations(flask_client):
    user = login(flask_client)
    disabled = Mailbox.create(
        user_id=user.id,
        email=random_email(),
        verified=True,
        flags=Mailbox.FLAG_ADMIN_DISABLED,
        flush=True,
    )
    alias = Alias.create_new_random(user)
    alias.mailbox_id = disabled.id
    Session.commit()

    response = flask_client.get(url_for("dashboard.aliases", alias_id=alias.id))

    assert response.status_code == 200
    assert b"disabled by an admin" in response.data
    assert f'id="mailbox-{alias.id}"'.encode() in response.data
    assert f'<option value="{disabled.id}"'.encode() not in response.data


def test_dashboard_resubmitting_delete_does_not_empty_trash(flask_client):
    user = login(
        flask_client,
        create_new_user(alias_delete_action=UserAliasDeleteAction.MoveToTrash),
    )
    alias = Alias.create_new_random(user)
    Session.commit()
    alias_id = alias.id
    for _ in range(2):
        response = flask_client.post(
            url_for("dashboard.index"),
            data={"form-name": "delete-alias", "alias-id": alias_id},
        )
        assert response.status_code == 302
        assert Alias.get(alias_id).is_trashed()


def test_detail_only_allows_changes_to_owned_aliases(flask_client):
    login(flask_client)
    alias = Alias.create_new_random(create_new_user())
    Session.commit()
    alias_id = alias.id
    response = flask_client.post(
        url_for("dashboard.aliases", alias_id=alias_id),
        data={"form-name": "delete-alias"},
    )
    assert response.status_code == 302
    assert Alias.get(alias_id).enabled
