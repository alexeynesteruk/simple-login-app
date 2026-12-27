from email.message import EmailMessage

import pytest
from aiosmtpd.smtp import Envelope
from flask import url_for

import email_handler
from app.db import Session
from app.email import status
from app.mail_sender import mail_sender
from app.models import (
    Alias,
    BlockedDomain,
    Contact,
    ForbiddenEnvelopeSender,
    UserAuditLog,
)
from app.sender_blacklist import is_sender_blocked_for_user
from tests.utils import create_new_user, login, random_domain


def _block(client, domain, scope="all"):
    response = client.post(
        url_for("dashboard.setting"),
        data={
            "form-name": "blocked-domains-add",
            "domain-name": domain,
            "domain-scope": scope,
        },
    )
    assert response.status_code == 302
    assert response.location.endswith("#blocked-domains")


def _deliver(alias, envelope_from, header_from):
    msg = EmailMessage()
    msg["From"] = header_from
    msg["To"] = alias.email
    msg["Subject"] = "Sender rule test"
    msg.set_content("Test")
    envelope = Envelope()
    envelope.mail_from = envelope_from
    envelope.rcpt_tos = [alias.email]
    assert email_handler.handle(envelope, msg) == status.E200


@mail_sender.store_emails_test_decorator
def test_domain_block_checks_envelope_for_existing_contacts(flask_client):
    user = login(flask_client)
    alias = Alias.create_new_random(user)
    domain = random_domain()
    sender = f"contact@{domain}"
    Session.commit()
    _deliver(alias, sender, sender)
    assert len(mail_sender.get_stored_emails()) == 1

    _block(flask_client, f"  {domain.upper()}.  ")
    _block(flask_client, domain)
    rule = BlockedDomain.filter_by(user_id=user.id).one()
    assert rule.domain == domain
    _deliver(alias, sender, sender)
    assert len(mail_sender.get_stored_emails()) == 1

    # Subdomains and a visible From match alone are out of scope.
    _deliver(alias, f"sender@sub.{domain}", sender)
    assert len(mail_sender.get_stored_emails()) == 2
    data = {"form-name": "blocked-domains-remove", "domain_id": rule.id}
    for name in ("wrong.example", domain):
        flask_client.post(
            url_for("dashboard.setting"), data={**data, "domain_name": name}
        )
        assert bool(BlockedDomain.get(rule.id)) == (name != domain)
    _deliver(alias, sender, sender)
    assert len(mail_sender.get_stored_emails()) == 3


@mail_sender.store_emails_test_decorator
def test_new_contact_rule_blocks_either_sender_and_preserves_existing_contacts(
    flask_client,
):
    user = login(flask_client)
    alias = Alias.create_new_random(user)
    domain = "news-" + random_domain()
    known = f"known@{domain}"
    Session.commit()
    _deliver(alias, known, known)
    _block(flask_client, domain.upper(), "new-contacts")
    _block(flask_client, domain, "new-contacts")
    rule = ForbiddenEnvelopeSender.filter_by(user_id=user.id).one()
    assert not BlockedDomain.get_by(user_id=user.id)
    page = flask_client.get(url_for("dashboard.setting")).get_data(as_text=True)
    assert f"Remove new contacts rule for {domain}" in page
    assert rule.pattern not in page
    _deliver(alias, known, known)
    _deliver(alias, f"relay@{domain.upper()}", "customer@other.lan")
    _deliver(alias, "relay@other.lan", f"new@{domain}")
    assert len(mail_sender.get_stored_emails()) == 2
    for address in ("customer@other.lan", f"new@{domain}"):
        assert Contact.get_by(alias_id=alias.id, website_email=address).block_forward
    assert not is_sender_blocked_for_user(create_new_user().id, [known])
    for other in (f"sub.{domain}", domain + ".example", domain.replace(".", "a")):
        assert not is_sender_blocked_for_user(user.id, [f"sender@{other}"])

    flask_client.post(
        url_for("dashboard.setting"),
        data={"form-name": "user-sender-blacklist-delete", "entry-id": rule.id},
    )
    assert not ForbiddenEnvelopeSender.get_by(user_id=user.id)
    assert not is_sender_blocked_for_user(user.id, [known])
    _deliver(alias, f"new@{domain}", f"new@{domain}")
    _deliver(alias, f"another@{domain}", f"another@{domain}")
    assert len(mail_sender.get_stored_emails()) == 3
    for action in ("add_sender_blacklist", "delete_sender_blacklist"):
        assert UserAuditLog.filter_by(user_id=user.id, action=action).count() == 1


@pytest.mark.parametrize(
    "domain",
    [
        "bad.*.com",
        "bad|good.example",
        "bad\n.example.org",
        "@example.com",
        "example.com..",
        "example",
        "https://example.com/path",
        "127.0.0.1",
        "a" * 63 + "." + "b" * 62 + ".com",
    ],
)
def test_reject_invalid_sender_domains(flask_client, domain):
    user = login(flask_client)
    for scope in ("all", "new-contacts"):
        _block(flask_client, domain, scope)
    assert not ForbiddenEnvelopeSender.get_by(user_id=user.id)
    assert not BlockedDomain.get_by(user_id=user.id)


def test_domain_rules_are_private_and_preserve_both_scopes(flask_client):
    domain = random_domain()
    create_new_user(email=f"another@{domain}")
    user = login(flask_client)
    for scope in ("all", "new-contacts"):
        _block(flask_client, domain, scope)
    _block(flask_client, random_domain(), "invalid")
    assert BlockedDomain.filter_by(user_id=user.id).one().domain == domain
    assert ForbiddenEnvelopeSender.filter_by(user_id=user.id).count() == 1
    page = flask_client.get(url_for("dashboard.setting")).get_data(as_text=True)
    assert f"Remove all senders rule for {domain}" in page
    assert f"Remove new contacts rule for {domain}" in page


def test_existing_and_admin_sender_rules_stay_separate(flask_client):
    user = login(flask_client)
    other = create_new_user()
    for user_id in (None, other.id):
        entry = ForbiddenEnvelopeSender.create(
            user_id=user_id, pattern="^reserved@", commit=True
        )
        flask_client.post(
            url_for("dashboard.setting"),
            data={"form-name": "user-sender-blacklist-delete", "entry-id": entry.id},
        )
        assert ForbiddenEnvelopeSender.get(entry.id)
    flask_client.post(
        url_for("dashboard.setting"),
        data={
            "form-name": "user-sender-blacklist-add",
            "pattern": "^no-?reply@",
            "comment": "<b>robots</b>",
        },
    )
    page = flask_client.get(url_for("dashboard.setting")).get_data(as_text=True)
    assert page.count("^reserved@") == 1
    assert "&lt;b&gt;robots&lt;/b&gt;" in page
    assert is_sender_blocked_for_user(user.id, ["noreply@example.org"])
