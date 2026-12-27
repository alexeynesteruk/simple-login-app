import json
import uuid

import pytest
from flask import url_for

from app.config import MFA_USER_ID
from app.db import Session
from app.models import Fido
from tests.utils import create_new_user, enter_sudo_mode, login
from tests.webauthn_utils import SecurityKey, options_from_page


def _legacy_credential(user, sign_count=7):
    # Match the 0.4.7 storage format, including missing transport metadata.
    key = SecurityKey()
    user.fido_uuid = str(uuid.uuid4())
    Session.flush()
    Fido.create(
        credential_id=key.credential_id,
        uuid=user.fido_uuid,
        public_key=key.public_key,
        sign_count=sign_count,
        name="Test Key",
        user_id=user.id,
        commit=True,
    )
    return key


def _start_mfa_session(flask_client, user):
    with flask_client.session_transaction() as sess:
        sess[MFA_USER_ID] = user.id


def test_register_then_authenticate_with_security_key(flask_client):
    user = login(flask_client)
    enter_sudo_mode(flask_client, user)
    key = SecurityKey()
    setup = url_for("dashboard.fido_setup")
    options = options_from_page(flask_client.get(setup))
    assert options["excludeCredentials"] == []
    assert options["attestation"] == "none"
    response = flask_client.post(
        setup,
        data={
            "key_name": "Test Key",
            "sk_assertion": key.registration(options["challenge"]),
        },
    )
    assert response.status_code == 200
    saved = Fido.get_by(user_id=user.id)
    assert saved.credential_id == key.credential_id
    assert saved.public_key == key.public_key
    assert saved.aaguid == str(key.aaguid)
    assert saved.authenticator_attachment == "cross-platform"
    assert saved.transports == ["usb", "nfc"]
    assert saved.sign_count == 0
    assert options["user"]["id"] == user.fido_uuid
    descriptor = {
        "type": "public-key",
        "id": key.credential_id,
        "transports": ["usb", "nfc"],
    }
    assert options_from_page(flask_client.get(setup))["excludeCredentials"] == [
        descriptor
    ]

    flask_client.get(url_for("auth.logout"))
    response = flask_client.post(
        url_for("auth.login"), data={"email": user.email, "password": "password"}
    )
    assert response.status_code == 302 and "/auth/fido" in response.location
    options = options_from_page(flask_client.get(response.location))
    assert options["allowCredentials"] == [descriptor]
    response = flask_client.post(
        "/auth/fido", data={"sk_assertion": key.assertion(options["challenge"], 1)}
    )
    assert response.status_code == 302
    assert Fido.get_by(user_id=user.id).sign_count == 1
    with flask_client.session_transaction() as sess:
        assert sess.get("_user_id") == user.get_id()
        assert MFA_USER_ID not in sess
        assert "fido_challenge" not in sess


def test_fido_login_updates_stored_sign_count(flask_client):
    """A successful WebAuthn login must persist the new sign count (SECBTY-2412)."""
    user = create_new_user()
    key = _legacy_credential(user)
    _start_mfa_session(flask_client, user)
    options = options_from_page(flask_client.get("/auth/fido"))
    assert options["allowCredentials"] == [
        {"type": "public-key", "id": key.credential_id}
    ]
    response = flask_client.post(
        "/auth/fido", data={"sk_assertion": key.assertion(options["challenge"], 42)}
    )
    assert response.status_code == 302
    Session.expire_all()
    assert Fido.get_by(user_id=user.id).sign_count == 42
    with flask_client.session_transaction() as sess:
        assert MFA_USER_ID not in sess
        assert sess.get("_user_id") == user.get_id()


@pytest.mark.parametrize("failure", ["counter", "missing", "expired", "malformed"])
def test_fido_login_failure_leaves_sign_count_unchanged(flask_client, failure):
    user = create_new_user()
    key = _legacy_credential(user)
    _start_mfa_session(flask_client, user)
    options = options_from_page(flask_client.get("/auth/fido"))
    with flask_client.session_transaction() as sess:
        if failure == "missing":
            del sess["fido_challenge"]
        elif failure == "expired":
            sess["fido_challenge"] = {**sess["fido_challenge"], "expires": 0}
    data = key.assertion(options["challenge"], 7 if failure == "counter" else 8)
    response = flask_client.post(
        "/auth/fido", data={"sk_assertion": "[]" if failure == "malformed" else data}
    )
    assert response.status_code == 200
    Session.expire_all()
    assert Fido.get_by(user_id=user.id).sign_count == 7
    with flask_client.session_transaction() as sess:
        assert sess.get(MFA_USER_ID) == user.id
        assert "_user_id" not in sess
        assert sess["fido_challenge"]["value"] != options["challenge"]


@pytest.mark.parametrize("failure", ["missing", "expired", "duplicate"])
def test_failed_setup_leaves_account_unchanged(flask_client, failure):
    user = login(flask_client)
    enter_sudo_mode(flask_client, user)
    key = (
        _legacy_credential(create_new_user())
        if failure == "duplicate"
        else SecurityKey()
    )
    path = url_for("dashboard.fido_setup")
    options = options_from_page(flask_client.get(path))
    with flask_client.session_transaction() as sess:
        if failure == "missing":
            del sess["fido_registration_challenge"]
        elif failure == "expired":
            sess["fido_registration_challenge"] = {
                **sess["fido_registration_challenge"],
                "expires": 0,
            }
    response = flask_client.post(
        path,
        data={
            "key_name": "Test Key",
            "sk_assertion": key.registration(options["challenge"]),
        },
    )
    assert response.status_code == 302
    assert not user.fido_enabled()
    assert Fido.get_by(user_id=user.id) is None


@pytest.mark.parametrize(
    "mode,verified,attachment,success",
    [
        ("hardware", True, "cross-platform", True),
        ("hardware", True, "platform", False),
        ("any", False, "cross-platform", False),
        ("any", True, "platform", True),
    ],
)
def test_admin_security_key_policy(
    flask_client, monkeypatch, mode, verified, attachment, success
):
    monkeypatch.setattr("app.dashboard.views.enter_admin.ADMIN_FIDO_REQUIRED", mode)
    user = login(flask_client)
    key = _legacy_credential(user)
    path = url_for("dashboard.enter_admin")
    options = options_from_page(flask_client.get(path))
    assert options["userVerification"] == "required"
    if mode == "hardware":
        assert options["allowCredentials"][0]["transports"] == ["usb", "nfc"]
    assertion = json.loads(
        key.assertion(options["challenge"], 8, user_verified=verified)
    )
    assertion["authenticatorAttachment"] = attachment
    response = flask_client.post(path, data={"sk_assertion": json.dumps(assertion)})
    assert response.status_code == 302
    with flask_client.session_transaction() as sess:
        assert ("admin_time" in sess) == success
        assert bool(sess.get("admin_hardware_auth")) == (
            success and attachment == "cross-platform"
        )
        assert "admin_fido_challenge" not in sess
    assert Fido.get_by(user_id=user.id).sign_count == (8 if success else 7)
