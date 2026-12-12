import base64
from email.mime.text import MIMEText
from pathlib import Path

import dkim

import email_handler
from app import config
from app.email import headers
from app.email_utils import add_dkim_signature
from app.mail_sender import mail_sender, sl_sendmail
from app.message_utils import message_to_bytes
from app.models import Alias, Mailbox
from tests.utils import create_new_user, random_email


def verify_signature(msg):
    public_key = Path("local_data/dkim.pub.key").read_bytes().splitlines()[1:-1]

    def dns_record(name, **kwargs):
        assert (
            name == f"{config.DKIM_SELECTOR}._domainkey.{config.EMAIL_DOMAIN}.".encode()
        )
        return b"v=DKIM1; k=rsa; p=" + b"".join(public_key)

    assert dkim.verify(message_to_bytes(msg), dnsfunc=dns_record)


@mail_sender.store_emails_test_decorator
def test_base64_lines_are_wrapped_before_signing(monkeypatch):
    monkeypatch.setattr(config, "DKIM_SELECTOR", "dkim2026")
    msg = MIMEText("short")
    msg[headers.FROM] = "sender@sl.lan"
    msg[headers.TO] = "receiver@example.org"
    msg.replace_header(headers.CONTENT_TRANSFER_ENCODING, "base64")
    msg.set_payload(base64.b64encode(b"long unwrapped text" * 20).decode())
    add_dkim_signature(msg, config.EMAIL_DOMAIN)
    sl_sendmail(msg[headers.FROM], msg[headers.TO], msg)
    (sent,) = mail_sender.get_stored_emails()
    assert all(len(line) <= 76 for line in sent.msg.get_payload().splitlines())
    verify_signature(sent.msg)


@mail_sender.store_emails_test_decorator
def test_reply_notification_signed_after_content_changes(flask_client):
    user = create_new_user()
    alias = Alias.create_new_random(user)
    other = Mailbox.create(
        user_id=user.id, email=random_email(), verified=True, flush=True
    )
    msg = MIMEText("Reply")
    msg[headers.FROM] = alias.email
    msg[headers.TO] = "contact@example.org"
    add_dkim_signature(msg, config.EMAIL_DOMAIN)
    verify_signature(msg)
    email_handler.notify_mailbox(
        alias,
        user.default_mailbox,
        other,
        msg,
        "reverse@sl.lan",
        "",
        config.EMAIL_DOMAIN,
    )
    (sent,) = mail_sender.get_stored_emails()
    assert sent.envelope_to == other.email
    assert sent.msg[headers.TO] == "reverse@sl.lan"
    verify_signature(sent.msg)
    verify_signature(msg)
