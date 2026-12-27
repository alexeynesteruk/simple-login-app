from __future__ import annotations

import base64
import email
import json
import os
import random
import tempfile
import uuid
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from email.message import Message
from io import BytesIO
from functools import wraps
from smtplib import SMTP, SMTPException
from typing import Optional, Dict, List, Callable

import sentry_sdk
import time
from attr import dataclass, field

from app import config, metrics, s3
from app.email import headers
from app.log import LOG
from app.message_utils import message_to_bytes, message_format_base64_parts


@dataclass
class SendRequest:
    SAVE_EXTENSION = "sendrequest"

    envelope_from: str
    envelope_to: str
    msg: Message
    mail_options: Dict = field(factory=dict)
    rcpt_options: Dict = field(factory=dict)
    is_forward: bool = False
    ignore_smtp_errors: bool = False
    retries: int = 0
    # Transient result of this submission, never restored from a saved message.
    queued_for_retry: bool = field(default=False, init=False)

    def to_bytes(self) -> bytes:
        serialized_message = message_to_bytes(self.msg)
        data = {
            "envelope_from": self.envelope_from,
            "envelope_to": self.envelope_to,
            "msg": base64.b64encode(serialized_message).decode("utf-8"),
            "mail_options": self.mail_options,
            "rcpt_options": self.rcpt_options,
            "is_forward": self.is_forward,
            "retries": self.retries,
        }
        return json.dumps(data).encode("utf-8")

    @staticmethod
    def load_from_file(file_path: str) -> SendRequest:
        with open(file_path, "rb") as fd:
            return SendRequest.load_from_bytes(fd.read())

    @staticmethod
    def load_from_bytes(data: bytes) -> SendRequest:
        decoded_data = json.loads(data)
        msg_data = base64.b64decode(decoded_data["msg"])
        msg = email.message_from_bytes(msg_data)
        return SendRequest(
            envelope_from=decoded_data["envelope_from"],
            envelope_to=decoded_data["envelope_to"],
            msg=msg,
            mail_options=decoded_data["mail_options"],
            rcpt_options=decoded_data["rcpt_options"],
            is_forward=decoded_data["is_forward"],
            retries=decoded_data.get("retries", 1),
        )

    def save_request_to_unsent_dir(self, prefix: str = "DeliveryFail"):
        file_name = (
            f"{prefix}-{int(time.time())}-{uuid.uuid4()}.{SendRequest.SAVE_EXTENSION}"
        )
        file_path = os.path.join(config.SAVE_UNSENT_DIR, file_name)
        self.save_request_to_file(file_path)
        self.queued_for_retry = True

    def save_request_to_s3_and_enqueue(self, prefix: str = "DeliveryFail") -> None:
        # Imported here: the job module imports this one.
        from app.jobs.send_unsent_email_job import SendUnsentEmailJob

        key = (
            f"{config.UNSENT_EMAIL_S3_PREFIX}{prefix}-{int(time.time())}-"
            f"{uuid.uuid4()}.{SendRequest.SAVE_EXTENSION}"
        )
        try:
            s3.upload_raw(key, BytesIO(self.to_bytes()))
            SendUnsentEmailJob(key, 1).store_job_in_independent_session()
            self.queued_for_retry = True
            LOG.i(f"Stored unsent message {key} and enqueued its resend job")
        except Exception:
            LOG.e(f"Could not store unsent message {key} in S3 and enqueue it")
            sentry_sdk.capture_exception()

    def save_request_to_file(self, file_path: str):
        file_contents = self.to_bytes()
        # Publish a complete file to the scheduler, preserving the previous
        # copy if writing an updated retry count fails.
        tmp = tempfile.NamedTemporaryFile(dir=os.path.dirname(file_path), delete=False)
        try:
            with tmp:
                tmp.write(file_contents)
            os.replace(tmp.name, file_path)
        except OSError:
            os.unlink(tmp.name)
            raise
        LOG.i(f"Saved unsent message {file_path}")


class MailSender:
    def __init__(self):
        self._pool: Optional[ThreadPoolExecutor] = None
        self._store_emails = False
        self._randomize_smtp_hosts = True
        self._emails_sent: List[SendRequest] = []

    def store_emails_instead_of_sending(self, store_emails: bool = True):
        self._store_emails = store_emails

    def purge_stored_emails(self):
        self._emails_sent = []

    def get_stored_emails(self) -> List[SendRequest]:
        return self._emails_sent

    def store_emails_test_decorator(self, fn: Callable) -> Callable:
        @wraps(fn)
        def wrapper(*args, **kwargs):
            self.purge_stored_emails()
            self.store_emails_instead_of_sending()
            try:
                return fn(*args, **kwargs)
            finally:
                self.purge_stored_emails()
                self.store_emails_instead_of_sending(False)

        return wrapper

    def enable_background_pool(self, max_workers=10):
        self._pool = ThreadPoolExecutor(max_workers=max_workers)

    def send(self, send_request: SendRequest, retries: int = 2) -> bool:
        """replace smtp.sendmail"""
        send_request.queued_for_retry = False
        if self._store_emails:
            self._emails_sent.append(send_request)
        if config.NOT_SEND_EMAIL:
            LOG.d(
                "send email with subject '%s', from '%s' to '%s'",
                send_request.msg[headers.SUBJECT],
                send_request.msg[headers.FROM],
                send_request.msg[headers.TO],
            )
            return True
        if not self._pool:
            return self._send_to_smtp(send_request, retries)
        else:
            self._pool.submit(self._send_to_smtp, send_request, retries)
            return True

    def _send_to_smtp(self, send_request: SendRequest, retries: int) -> bool:
        servers_to_try = [
            (server, config.POSTFIX_PORT) for server in config.POSTFIX_SERVERS
        ]
        if self._randomize_smtp_hosts:
            random.shuffle(servers_to_try)
        if config.POSTFIX_BACKUP_SERVERS:
            servers_to_try.extend(
                (server, config.POSTFIX_BACKUP_PORT)
                for server in config.POSTFIX_BACKUP_SERVERS
            )
        servers_tried = 0
        for server_hostname, default_port in servers_to_try:
            servers_tried += 1
            start = time.time()
            try:
                return self.__send_to_server(
                    server_hostname, default_port, send_request
                )
            # OSError covers TimeoutError, ConnectionRefusedError and also
            # ConnectionResetError, BrokenPipeError, ssl.SSLError or DNS errors.
            # Any of them must fail over to the next server instead of bubbling
            # up to the caller and losing the email.
            except (SMTPException, OSError) as e:
                LOG.w(f"Got error {e} while sending email to {server_hostname}")
                metrics.record_event("SmtpError", {"error": e.__class__})
            finally:
                metrics.record_metric("Custom/smtp_servers_tried", servers_tried)
                metrics.record_metric("Custom/smtp_sending_time", time.time() - start)
        if retries > 0:
            LOG.warning(
                f"Retrying sending email due to error. {retries} retries left. Will wait {0.3 * retries} seconds."
            )
            time.sleep(0.3 * retries)
            return self._send_to_smtp(send_request, retries - 1)
        else:
            if send_request.ignore_smtp_errors:
                LOG.w("Ignore smtp error and skip saving to fs email")
                return False
            if config.UNSENT_EMAIL_STORAGE == "s3":
                send_request.save_request_to_s3_and_enqueue()
            elif config.SAVE_UNSENT_DIR:
                try:
                    send_request.save_request_to_unsent_dir()
                except OSError:
                    LOG.e("Could not save unsent message to disk", exc_info=True)
                    sentry_sdk.capture_exception()
            return False

    def __send_to_server(
        self, server_host: str, default_port: int, send_request: SendRequest
    ):
        start = time.time()
        server_split = server_host.split(":")
        if len(server_split) == 1:
            server_host = server_split[0]
            server_port = default_port
        else:
            server_host = server_split[0]
            server_port = server_split[1]
        with closing(
            SMTP(
                host=server_host,
                port=server_port,
                timeout=config.POSTFIX_CONNECT_TIMEOUT,
            )
        ) as smtp:
            smtp.sock.settimeout(config.POSTFIX_TIMEOUT)

            if config.POSTFIX_SUBMISSION_TLS:
                smtp.starttls()

            elapsed = time.time() - start
            LOG.d(
                f"Getting a smtp connection to {server_host}:{server_port} takes seconds {elapsed:.3} seconds"
            )
            metrics.record_metric("Custom/smtp_connection_time", elapsed)

            # smtp.send_message has UnicodeEncodeError
            # encode message raw directly instead
            LOG.d(
                "Sendmail mail_from:%s, rcpt_to:%s, header_from:%s, header_to:%s, header_cc:%s",
                send_request.envelope_from,
                send_request.envelope_to,
                send_request.msg[headers.FROM],
                send_request.msg[headers.TO],
                send_request.msg[headers.CC],
            )
            smtp.sendmail(
                send_request.envelope_from,
                send_request.envelope_to,
                message_to_bytes(send_request.msg),
                send_request.mail_options,
                send_request.rcpt_options,
            )
            # DATA has already been accepted. A QUIT failure must not trigger
            # another delivery through a backup relay or the retry queue.
            try:
                smtp.quit()
            except (SMTPException, OSError) as e:
                LOG.w(f"SMTP QUIT failed after message acceptance: {e}")
        LOG.d(
            f"Email sent using {server_host}:{server_port} from {send_request.envelope_from} to {send_request.envelope_to}"
        )
        return True


mail_sender = MailSender()


def _move_to_failed_dir(file_path: str, prefix: str) -> str:
    # Move the saved request itself, so an unavailable archive directory
    # can never leave the queue without a copy of the message.
    failed_file_dir = os.path.join(config.SAVE_UNSENT_DIR, "failed")
    os.makedirs(failed_file_dir, exist_ok=True)
    target = os.path.join(failed_file_dir, f"{prefix}-{os.path.basename(file_path)}")
    os.replace(file_path, target)
    return target


def load_unsent_mails_from_fs_and_resend():
    if not config.SAVE_UNSENT_DIR:
        return
    for filename in os.listdir(config.SAVE_UNSENT_DIR):
        (_, extension) = os.path.splitext(filename)
        if extension[1:] != SendRequest.SAVE_EXTENSION:
            LOG.i(f"Skipping {filename} does not have the proper extension")
            continue
        full_file_path = os.path.join(config.SAVE_UNSENT_DIR, filename)
        if not os.path.isfile(full_file_path):
            LOG.i(f"Skipping {filename} as it's not a file")
            continue
        LOG.i(f"Trying to re-deliver email {filename}")
        try:
            send_request = SendRequest.load_from_file(full_file_path)
            send_request.retries += 1
        except Exception as e:
            LOG.e(f"Cannot load {filename}. Error {e}")
            continue
        try:
            send_request.ignore_smtp_errors = True
            delivered = mail_sender.send(send_request, 2)
        except Exception as e:
            archived = _move_to_failed_dir(full_file_path, e.__class__.__name__)
            LOG.e(
                "email sending failed with error:%s "
                "envelope %s -> %s, mail %s -> %s saved to %s",
                e,
                send_request.envelope_from,
                send_request.envelope_to,
                send_request.msg[headers.FROM],
                send_request.msg[headers.TO],
                archived,
            )
            continue
        if delivered:
            os.unlink(full_file_path)
            metrics.record_event("DeliverUnsentEmail", {"delivered": "true"})
        else:
            if send_request.retries > 2:
                _move_to_failed_dir(full_file_path, "DeliveryRetryFail")
            else:
                send_request.save_request_to_file(full_file_path)
            metrics.record_event("DeliverUnsentEmail", {"delivered": "false"})


@sentry_sdk.trace
def sl_sendmail(
    envelope_from: str,
    envelope_to: str,
    msg: Message,
    mail_options=(),
    rcpt_options=(),
    is_forward: bool = False,
    retries=2,
    ignore_smtp_error=False,
) -> bool:
    """Return whether SMTP accepted the message or a retry was queued."""
    if not msg.get(headers.DKIM_SIGNATURE):
        message_format_base64_parts(msg)
    send_request = SendRequest(
        envelope_from,
        envelope_to,
        msg,
        mail_options,
        rcpt_options,
        is_forward,
        ignore_smtp_error,
    )
    return mail_sender.send(send_request, retries) or send_request.queued_for_retry
