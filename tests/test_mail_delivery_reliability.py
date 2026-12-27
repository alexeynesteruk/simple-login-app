from email.message import EmailMessage
from smtplib import SMTPResponseException
from unittest.mock import patch

import pytest
from aiosmtpd.smtp import Envelope

import email_handler
from app import config
from app.db import Session
from app.email import headers, status
from app.jobs.send_unsent_email_job import SendUnsentEmailJob
from app.mail_sender import SendRequest, mail_sender, sl_sendmail
from app.models import Alias, AliasMailbox, Contact, EmailLog, Mailbox
from app.utils import random_string
from tests.utils import create_new_user, random_email


def _message(sender, recipient):
    envelope = Envelope()
    envelope.mail_from = sender
    envelope.rcpt_tos = [recipient]
    msg = EmailMessage()
    msg[headers.FROM] = sender
    msg[headers.TO] = recipient
    msg[headers.SUBJECT] = "Delivery test"
    msg.set_content("Message body")
    return envelope, msg


def _create_alias_and_contact():
    user = create_new_user()
    alias = Alias.create_new_random(user)
    Session.flush()
    contact = Contact.create(
        user_id=user.id,
        alias_id=alias.id,
        website_email=random_email(),
        reply_email=f"{random_string(10)}@{config.EMAIL_DOMAIN}",
        commit=True,
    )
    return alias, contact


@pytest.fixture
def smtp(monkeypatch):
    monkeypatch.setattr(config, "NOT_SEND_EMAIL", False)
    monkeypatch.setattr(config, "POSTFIX_SERVERS", ["primary"])
    monkeypatch.setattr(config, "POSTFIX_BACKUP_SERVERS", ["backup"])
    monkeypatch.setattr(config, "UNSENT_EMAIL_STORAGE", "fs")
    monkeypatch.setattr(config, "SAVE_UNSENT_DIR", None)
    with patch("app.mail_sender.SMTP") as server, patch("app.mail_sender.time.sleep"):
        yield server.return_value


def test_smtp_quit_failure_after_acceptance_does_not_resend(smtp):
    smtp.quit.side_effect = SMTPResponseException(421, b"Stopping")
    envelope, msg = _message(random_email(), random_email())
    assert sl_sendmail(envelope.mail_from, envelope.rcpt_tos[0], msg)
    smtp.sendmail.assert_called_once()
    smtp.quit.assert_called_once()
    smtp.close.assert_called_once()


@pytest.mark.parametrize("storage", ["none", "fs", "fs-error", "s3", "s3-error"])
def test_smtp_failure_only_accepted_if_queued(smtp, tmp_path, monkeypatch, storage):
    smtp.sendmail.side_effect = ConnectionResetError()
    envelope, msg = _message(random_email(), random_email())
    if storage.startswith("fs"):
        directory = tmp_path if storage == "fs" else tmp_path / "missing"
        monkeypatch.setattr(config, "SAVE_UNSENT_DIR", str(directory))
    elif storage.startswith("s3"):
        monkeypatch.setattr(config, "UNSENT_EMAIL_STORAGE", "s3")

    with (
        patch("app.mail_sender.s3.upload_raw") as upload,
        patch.object(SendUnsentEmailJob, "store_job_in_independent_session") as enqueue,
    ):
        if storage == "s3-error":
            enqueue.side_effect = RuntimeError("Cannot enqueue")
        accepted = sl_sendmail(envelope.mail_from, envelope.rcpt_tos[0], msg, retries=0)
        assert accepted is (storage in ("fs", "s3"))
        if storage.startswith("s3"):
            upload.assert_called_once()
            enqueue.assert_called_once()
        if storage == "fs":
            (saved,) = tmp_path.glob("*.sendrequest")
            assert not SendRequest.load_from_file(saved).queued_for_retry


@pytest.mark.parametrize("reply", [True, False], ids=["reply", "forward"])
def test_no_handoff_or_retry_returns_temporary_failure(flask_client, smtp, reply):
    alias, contact = _create_alias_and_contact()
    if reply:
        envelope, msg = _message(alias.mailbox.email, contact.reply_email)
    else:
        envelope, msg = _message(contact.website_email, alias.email)
    smtp.sendmail.side_effect = ConnectionRefusedError()
    assert email_handler.handle(envelope, msg) == status.E407
    assert not EmailLog.filter_by(alias_id=alias.id).count()


@mail_sender.store_emails_test_decorator
def test_noreply_recipient_does_not_skip_other_recipients(flask_client):
    alias, contact = _create_alias_and_contact()
    envelope, msg = _message(contact.website_email, alias.email)
    envelope.rcpt_tos.insert(0, config.NOREPLY_EMAIL)
    assert email_handler.handle(envelope, msg) == status.E200
    (sent,) = mail_sender.get_stored_emails()
    assert sent.envelope_to == alias.mailbox.email


@mail_sender.store_emails_test_decorator
def test_reply_keeps_log_and_skips_disabled_notification_mailboxes(flask_client):
    alias, contact = _create_alias_and_contact()
    for address, options in (
        ("admin-disabled", {"flags": Mailbox.FLAG_ADMIN_DISABLED}),
        ("disabled", {"disabled": True}),
        ("first", {}),
        ("second", {}),
    ):
        other = Mailbox.create(
            user_id=alias.user_id,
            email=f"{address}@example.org",
            verified=True,
            flush=True,
            **options,
        )
        AliasMailbox.create(alias_id=alias.id, mailbox_id=other.id)
    Session.commit()
    envelope, msg = _message(alias.mailbox.email, contact.reply_email)
    with patch.object(
        email_handler, "notify_mailbox", side_effect=[OSError("first failed"), True]
    ) as notify:
        assert email_handler.handle(envelope, msg) == status.E200
    assert [c.args[2].email for c in notify.call_args_list] == [
        "first@example.org",
        "second@example.org",
    ]
    (sent,) = mail_sender.get_stored_emails()
    assert sent.envelope_to == contact.website_email
    assert EmailLog.filter_by(alias_id=alias.id, is_reply=True).count() == 1


@pytest.mark.parametrize("saved", [False, True])
def test_partial_delivery_keeps_failed_recipient_retryable(
    flask_client, smtp, tmp_path, monkeypatch, saved
):
    alias, contact = _create_alias_and_contact()
    other = Alias.create_new_random(alias.user)
    Session.commit()
    envelope, msg = _message(contact.website_email, alias.email)
    envelope.rcpt_tos.append(other.email)
    if saved:
        monkeypatch.setattr(config, "SAVE_UNSENT_DIR", str(tmp_path))
    smtp.sendmail.side_effect = [{}] + [ConnectionRefusedError()] * 6

    assert email_handler.handle(envelope, msg) == (
        status.E200 if saved else status.E407
    )
    assert len(list(tmp_path.glob("*.sendrequest"))) == int(saved)
