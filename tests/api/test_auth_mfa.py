import pyotp
import pytest
from flask import url_for

from app.api.base import MFA_KEY_MAX_AGE_SECONDS, mfa_signer
from app.db import Session
from tests.utils import create_new_user


def test_auth_mfa_success(flask_client):
    user = create_new_user()
    user.enable_otp = True
    user.otp_secret = pyotp.random_base32()

    totp = pyotp.TOTP(user.otp_secret)
    Session.commit()
    login = flask_client.post(
        "/api/auth/login",
        json={"email": user.email, "password": "password", "device": "Test Device"},
    )
    assert login.status_code == 200
    mfa_key = login.json["mfa_key"]

    r = flask_client.post(
        url_for("api.auth_mfa"),
        json={"mfa_token": totp.now(), "mfa_key": mfa_key, "device": "Test Device"},
    )

    assert r.status_code == 200
    assert r.json["api_key"]
    assert r.json["email"]
    assert r.json["name"] == "Test User"


def test_auth_wrong_mfa_key(flask_client):
    user = create_new_user()
    user.enable_otp = True
    user.otp_secret = pyotp.random_base32()

    totp = pyotp.TOTP(user.otp_secret)

    r = flask_client.post(
        url_for("api.auth_mfa"),
        json={
            "mfa_token": totp.now(),
            "mfa_key": "wrong mfa key",
            "device": "Test Device",
        },
    )

    assert r.status_code == 400
    assert r.json["error"]


def test_mfa_cannot_issue_key_after_account_disabled(flask_client):
    user = create_new_user()
    user.enable_otp = True
    user.otp_secret = pyotp.random_base32()
    signed = mfa_signer.sign(str(user.id)).decode()
    user.disabled = True
    Session.commit()
    response = flask_client.post(
        url_for("api.auth_mfa"),
        json={"mfa_token": pyotp.TOTP(user.otp_secret).now(), "mfa_key": signed},
    )
    assert response.status_code == 400
    assert "api_key" not in response.json


def test_expired_mfa_key_requires_fresh_login(flask_client, monkeypatch):
    user = create_new_user()
    user.enable_otp = True
    user.otp_secret = pyotp.random_base32()
    Session.commit()
    now = mfa_signer.get_timestamp()
    signed = mfa_signer.sign(str(user.id)).decode()
    monkeypatch.setattr(
        mfa_signer, "get_timestamp", lambda: now + MFA_KEY_MAX_AGE_SECONDS + 2
    )
    response = flask_client.post(
        url_for("api.auth_mfa"),
        json={"mfa_token": pyotp.TOTP(user.otp_secret).now(), "mfa_key": signed},
    )
    assert response.status_code == 400
    assert response.json["error"] == "Invalid mfa_key"


@pytest.mark.parametrize("token", [None, {}, [], True, "123", "１２３４５６"])
def test_mfa_rejects_invalid_token_shapes(flask_client, token):
    user = create_new_user()
    user.enable_otp = True
    user.otp_secret = pyotp.random_base32()
    Session.commit()
    response = flask_client.post(
        url_for("api.auth_mfa"),
        json={"mfa_token": token, "mfa_key": mfa_signer.sign(str(user.id)).decode()},
    )
    assert response.status_code == 400
    assert response.json["error"] == "Wrong TOTP Token"


def test_mfa_code_cannot_be_reused_as_a_number(flask_client, monkeypatch):
    user = create_new_user()
    user.enable_otp = True
    user.otp_secret = pyotp.random_base32()
    Session.commit()
    key = mfa_signer.sign(str(user.id)).decode()
    monkeypatch.setattr(
        pyotp.TOTP, "verify", lambda self, token, **kw: token == "012345"
    )
    for token, expected in [("012345", 200), (12345, 400)]:
        response = flask_client.post(
            url_for("api.auth_mfa"),
            json={"mfa_token": token, "mfa_key": key, "device": "Test Device"},
        )
        assert response.status_code == expected
