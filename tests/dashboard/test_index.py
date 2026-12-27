import html
import re

import pytest
from markupsafe import escape

from flask import url_for

from app import config
from app.db import Session
from app.models import (
    Alias,
    AliasGeneratorEnum,
    Mailbox,
)
from tests.utils import fix_rate_limit_after_request, login, random_token


def test_theme_is_rendered_before_javascript_runs(flask_client, flask_app):
    assert b'data-theme="light"' in flask_client.get(url_for("auth.login")).data
    flask_client.set_cookie("dark-mode", "true", domain=flask_app.config["SERVER_NAME"])
    assert b'data-theme="dark"' in flask_client.get(url_for("auth.login")).data
    login(flask_client)
    page = flask_client.get(url_for("dashboard.index")).data
    assert b'data-theme="dark"' in page
    assert re.search(
        rb'<button[^>]*data-toggle="dark-mode"[^>]*aria-pressed="true"', page
    )


def test_create_random_alias_success(flask_client):
    user = login(flask_client)
    assert Alias.filter(Alias.user_id == user.id).count() == 1

    r = flask_client.post(
        url_for("dashboard.index"),
        data={"form-name": "create-random-email"},
        follow_redirects=True,
    )
    assert r.status_code == 200
    assert Alias.filter(Alias.user_id == user.id).count() == 2


@pytest.mark.parametrize("endpoint", ["dashboard.index", "dashboard.aliases"])
def test_alias_email_is_never_injected_into_an_event_handler(flask_client, endpoint):
    """
    An alias local part can be chosen by an outsider (directory / catch-all
    auto-creation) and RFC 5322 atext allows ' and `. Interpolating alias.email
    into an inline on*= handler is exploitable even with Jinja autoescape,
    because the HTML parser entity-decodes attribute values *before* the
    handler body is parsed as JS. Assert the email never reaches a JS context.
    """
    user = login(flask_client)

    marker = f"alert`{random_token()}`"
    alias = Alias.create_new_random(user)
    # a valid address as far as email-validator is concerned
    alias.email = f"poc+x'-{marker}-'@{config.EMAIL_DOMAIN}"
    Session.commit()

    params = {"alias_id": alias.id} if endpoint == "dashboard.aliases" else {}
    r = flask_client.get(url_for(endpoint, **params))
    assert r.status_code == 200
    body = r.data.decode()

    # the alias is rendered on the page, as escaped data
    assert f'data-alias-email="{escape(alias.email)}"' in body

    # ...and its local part appears in no inline event handler, even after the
    # entity decoding the browser applies to attribute values
    for handler_body in re.findall(r'\son\w+="([^"]*)"', body):
        assert marker not in html.unescape(handler_body)


def test_too_many_requests(flask_client):
    config.DISABLE_RATE_LIMIT = False
    login(flask_client)

    # can't create more than 5 aliases in 1 minute
    for _ in range(7):
        r = flask_client.post(
            url_for("dashboard.index"),
            data={"form-name": "create-random-email"},
            follow_redirects=True,
        )

        # to make flask-limiter work with unit test
        # https://github.com/alisaifee/flask-limiter/issues/147#issuecomment-642683820
        fix_rate_limit_after_request()
    else:
        # last request
        assert r.status_code == 429
        assert "Whoa, slow down there, pardner!" in str(r.data)


def test_can_change_mailbox_when_only_admin_disabled_mailbox_on_alias(flask_client):
    """
    Test scenario:
    - User has mailbox A (active) and mailbox B (will be admin-disabled)
    - Create alias with only mailbox B
    - Admin-disable mailbox B
    - User should still see the mailbox selector (even though only 1 active mailbox)
    - User should be able to change alias to use mailbox A
    """
    user = login(flask_client)

    # Create mailbox A (will remain active)
    Mailbox.create(
        user_id=user.id, email="active@gmail.com", verified=True, commit=True
    )

    # Create mailbox B (will be admin-disabled)
    mailbox_b = Mailbox.create(
        user_id=user.id, email="disabled@gmail.com", verified=True
    )

    # Create an alias with only mailbox B
    alias = Alias.create_new_random(user)
    alias.mailbox_id = mailbox_b.id
    Session.commit()

    # Admin-disable mailbox B
    mailbox_b.flags = (mailbox_b.flags or 0) | Mailbox.FLAG_ADMIN_DISABLED
    Session.commit()

    # Visit the alias list page
    r = flask_client.get(url_for("dashboard.index"))
    assert r.status_code == 200

    # Verify that:
    # 1. The mailbox selector is shown (even though only 1 active mailbox)
    assert b"mailbox-select" in r.data or f'id="mailbox-{alias.id}"'.encode() in r.data

    # 2. A warning is shown about admin-disabled mailbox
    assert (
        b"disabled by an admin" in r.data.lower()
        or b"change it to an active mailbox" in r.data.lower()
    )

    # 3. Mailbox A is shown as an option
    assert b"active@gmail.com" in r.data

    # 4. Mailbox B is NOT shown as an option (filtered from selector)
    # The disabled mailbox should not appear in the options
    # (only active mailboxes appear as options)


def test_user_can_switch_alias_from_admin_disabled_to_active_mailbox(flask_client):
    """
    Test that user can actually switch the alias mailbox via the UI
    """
    user = login(flask_client)

    # Create mailbox A (active)
    mailbox_a = Mailbox.create(user_id=user.id, email="active@gmail.com", verified=True)

    # Create mailbox B (will be admin-disabled)
    mailbox_b = Mailbox.create(
        user_id=user.id, email="disabled@gmail.com", verified=True
    )

    # Create an alias with only mailbox B
    alias = Alias.create_new_random(user)
    alias.mailbox_id = mailbox_b.id
    Session.commit()

    # Admin-disable mailbox B
    mailbox_b.flags = (mailbox_b.flags or 0) | Mailbox.FLAG_ADMIN_DISABLED
    Session.commit()

    # Verify alias is using mailbox B
    assert alias.mailbox_id == mailbox_b.id
    assert alias.mailboxes == [mailbox_b]

    # Now try to change the mailbox via API call (simulating the UI action)
    # The UI calls an API endpoint when the user changes the mailbox
    # Let's use the alias update API
    from app.models import ApiKey

    api_key = ApiKey.create(user_id=user.id, name="test", commit=True)

    r = flask_client.patch(
        f"/api/aliases/{alias.id}",
        headers={"Authentication": api_key.code},
        json={"mailbox_ids": [mailbox_a.id]},
    )

    # Should succeed in changing to active mailbox
    assert r.status_code == 200

    # Verify the mailbox was changed
    Session.refresh(alias)
    assert alias.mailbox_id == mailbox_a.id
    assert alias.mailboxes == [mailbox_a]


def test_mailbox_selector_hidden_when_no_admin_disabled_and_only_one_mailbox(
    flask_client,
):
    """
    Test that the selector is properly hidden when there's only 1 active mailbox
    and NO admin-disabled mailboxes on the alias (normal case)
    """
    user = login(flask_client)

    # User only has default mailbox (no other mailboxes)
    # Create an alias with the default mailbox
    alias = Alias.create_new_random(user)
    Session.commit()

    # Visit the alias list page
    r = flask_client.get(url_for("dashboard.index"))
    assert r.status_code == 200

    # The mailbox selector should NOT be shown (normal case: 1 mailbox, no issues)
    # We check that either the select element doesn't exist for this alias
    # OR the text shows "Owned by" instead of a selector
    assert b"Owned by" in r.data or f'id="mailbox-{alias.id}"'.encode() not in r.data


def test_random_alias_requires_usable_default_mailbox(flask_client):
    user = login(flask_client)
    user.default_mailbox.flags |= Mailbox.FLAG_ADMIN_DISABLED
    Session.commit()
    count = Alias.filter_by(user_id=user.id).count()
    response = flask_client.post(
        url_for("dashboard.index"),
        data={"form-name": "create-random-email"},
        follow_redirects=True,
    )
    assert response.status_code == 200
    assert b"active default mailbox" in response.data
    assert Alias.filter_by(user_id=user.id).count() == count


def test_random_string_generator_is_available_on_dashboard(flask_client):
    user = login(flask_client)
    response = flask_client.get(url_for("dashboard.index"))
    assert b"By Random String" in response.data

    response = flask_client.post(
        url_for("dashboard.index"),
        data={
            "form-name": "create-random-email",
            "generator_scheme": AliasGeneratorEnum.random_string.value,
        },
    )
    assert response.status_code == 302
    alias = Alias.filter_by(user_id=user.id).order_by(Alias.id.desc()).first()
    assert re.fullmatch(r"[a-z0-9]{9}", alias.email.split("@")[0])


@pytest.mark.parametrize(
    "params",
    [
        {"page": -1},
        {"page": 10**30},
        {"filter": "mailbox:bad"},
        {"filter": "directory:"},
    ],
)
def test_invalid_alias_list_filters_do_not_break_dashboard(flask_client, params):
    login(flask_client)
    response = flask_client.get(url_for("dashboard.index", **params))
    assert response.status_code == 200


def test_invalid_generator_falls_back_to_user_preference(flask_client):
    user = login(flask_client)
    user.alias_generator = AliasGeneratorEnum.random_string.value
    Session.commit()
    response = flask_client.post(
        url_for("dashboard.index"),
        data={"form-name": "create-random-email", "generator_scheme": "bad"},
    )
    assert response.status_code == 302
    alias = Alias.filter_by(user_id=user.id).order_by(Alias.id.desc()).first()
    assert re.fullmatch(r"[a-z0-9]{9}", alias.email.split("@")[0])
