import asyncio
from unittest.mock import Mock, patch

import arrow
import pytest

import cron
from app import config
from app.db import Session
from app.models import Alias, Hibp, HibpNotifiedAlias
from tests.utils import create_new_user, random_token


def test_rate_limited_alias_stays_due():
    alias = Mock(enabled=True, hibp_last_check=None)
    alias.user.disabled = False
    alias.user.delete_on = None
    alias.user.enable_data_breach_check = True
    alias.is_trashed.return_value = False
    alias.is_created_from_partner.return_value = False
    alias.email = "test@example.org"
    queue = asyncio.Queue()
    queue.put_nowait(1)
    with (
        patch.object(Alias, "get", return_value=alias),
        patch.object(cron, "Session"),
        patch.object(cron.requests, "get") as get,
        patch.object(cron.asyncio, "sleep") as sleep,
    ):
        get.return_value.status_code = 429
        get.return_value.headers = {"Retry-After": "120"}
        asyncio.run(cron._hibp_check("test", queue))
    sleep.assert_awaited_once_with(120)
    assert alias.hibp_last_check is None


@pytest.mark.parametrize("last_id, starts", [(None, []), (10000, [0, 10000])])
def test_hibp_includes_final_batch(monkeypatch, last_id, starts):
    monkeypatch.setattr(config, "HIBP_API_KEYS", ["test"])
    with (
        patch.object(cron.requests, "get") as get,
        patch.object(cron, "Session") as session,
        patch.object(cron, "get_alias_to_check_hibp", return_value=[]) as batches,
    ):
        get.return_value.json.return_value = []
        session.query.return_value.scalar.return_value = last_id
        asyncio.run(cron.check_hibp())
    assert [call.args[2] for call in batches.call_args_list] == starts


def test_breach_alerts_only_include_new_aliases_for_opted_in_users(flask_client):
    user = create_new_user()
    user.enable_data_breach_check = True
    opted_out = create_new_user()
    opted_out.enable_data_breach_check = False
    breach = Hibp.create(name=random_token(), date=arrow.utcnow(), flush=True)
    previous, new, skipped = [
        Alias.create_new_random(owner) for owner in (user, user, opted_out)
    ]
    for alias in (previous, new, skipped):
        alias.hibp_breaches.append(breach)
    Session.flush()
    HibpNotifiedAlias.create(alias_id=previous.id, user_id=user.id, commit=True)
    with patch.object(cron, "send_email") as send:
        cron.notify_hibp()
        cron.notify_hibp()
    send.assert_called_once()
    assert send.call_args.args[0] == user.email
    body = send.call_args.args[2]
    assert new.email in body
    assert previous.email not in body
    assert HibpNotifiedAlias.filter_by(user_id=user.id).count() == 2
    assert not HibpNotifiedAlias.filter_by(user_id=opted_out.id).count()
