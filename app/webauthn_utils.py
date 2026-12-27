"""Adapt the existing security-key forms and stored COSE keys to WebAuthn."""

import json
from time import time

import webauthn
from flask import session
from webauthn.helpers import (
    base64url_to_bytes,
    bytes_to_base64url,
    options_to_json_dict,
    parse_authentication_credential_json,
    parse_registration_credential_json,
)
from webauthn.helpers.structs import (
    AuthenticatorAttachment,
    AuthenticatorSelectionCriteria,
    AuthenticatorTransport,
    PublicKeyCredentialDescriptor,
    UserVerificationRequirement,
)

from app.config import RP_ID, URL
from app.log import LOG
from app.models import Fido, User

# The browser has a 60-second timeout. Allow time for rendering and submission.
_CHALLENGE_LIFETIME = 120


def _issue_challenge(key: str, user: User, options) -> dict:
    result = options_to_json_dict(options)
    session[key] = {
        "user_id": user.id,
        "value": result["challenge"],
        "expires": time() + _CHALLENGE_LIFETIME,
    }
    return result


def _consume_challenge(key: str, user: User) -> bytes:
    saved = session.pop(key, None)
    if (
        not isinstance(saved, dict)
        or saved.get("user_id") != user.id
        or saved.get("expires", 0) <= time()
        or not saved.get("value")
    ):
        raise ValueError("Missing or expired security key challenge")
    return base64url_to_bytes(saved["value"])


def _credentials(user: User) -> list[PublicKeyCredentialDescriptor]:
    if not user.fido_uuid:
        return []
    descriptors = []
    for key in Fido.filter_by(uuid=user.fido_uuid):
        try:
            credential_id = base64url_to_bytes(key.credential_id)
        except ValueError:
            # One malformed legacy row must not block other registered keys.
            LOG.w("Skipping unreadable security key ID for row %s", key.id)
            continue
        # Older security keys have no transport metadata. Omitting the hint
        # lets the browser discover the available transport.
        transports = key.transports if isinstance(key.transports, list) else []
        descriptors.append(
            PublicKeyCredentialDescriptor(
                id=credential_id,
                transports=[
                    AuthenticatorTransport(t)
                    for t in transports
                    if isinstance(t, str) and t in AuthenticatorTransport
                ],
            )
        )
    return descriptors


def registration_options(user: User, fido_uuid: str) -> dict:
    options = webauthn.generate_registration_options(
        rp_id=RP_ID,
        rp_name="SimpleLogin",
        # The original JS decoded the UUID as base64url before passing it
        # to the authenticator. Preserve that same opaque user handle.
        user_id=base64url_to_bytes(fido_uuid),
        user_name=user.email,
        user_display_name=user.name or user.email,
        authenticator_selection=AuthenticatorSelectionCriteria(
            user_verification=UserVerificationRequirement.DISCOURAGED
        ),
        exclude_credentials=_credentials(user),
    )
    return _issue_challenge("fido_registration_challenge", user, options)


def _payload(data: str) -> dict:
    payload = json.loads(data)
    if not isinstance(payload, dict):
        raise ValueError("Expected a credential object")
    return payload


def verify_registration(user: User, data: str):
    challenge = _consume_challenge("fido_registration_challenge", user)
    payload = _payload(data)
    credential = parse_registration_credential_json(
        {
            **payload,
            "response": {
                "attestationObject": payload["attObj"],
                "clientDataJSON": payload["clientData"],
                "transports": payload.get("transports"),
            },
        }
    )
    verified = webauthn.verify_registration_response(
        credential=credential,
        expected_challenge=challenge,
        expected_rp_id=RP_ID,
        expected_origin=URL,
    )
    if verified.credential_id != credential.raw_id:
        raise ValueError("Inconsistent credential ID")
    return credential, verified


def assertion_options(user: User, *, admin: bool = False) -> dict:
    options = webauthn.generate_authentication_options(
        rp_id=RP_ID,
        allow_credentials=_credentials(user),
        user_verification=(
            UserVerificationRequirement.REQUIRED
            if admin
            else UserVerificationRequirement.DISCOURAGED
        ),
    )
    key = "admin_fido_challenge" if admin else "fido_challenge"
    return _issue_challenge(key, user, options)


def verify_assertion(
    user: User, data: str, *, admin: bool = False
) -> AuthenticatorAttachment | None:
    key = "admin_fido_challenge" if admin else "fido_challenge"
    challenge = _consume_challenge(key, user)
    payload = _payload(data)
    # static/assets/js/vendors/webauthn.js posts a flat form object and a
    # hex signature. The verifier expects the WebAuthn JSON wire format.
    credential = parse_authentication_credential_json(
        {
            **payload,
            "response": {
                "authenticatorData": payload["authData"],
                "clientDataJSON": payload["clientData"],
                "signature": bytes_to_base64url(bytes.fromhex(payload["signature"])),
            },
        }
    )
    # Serialize updates to the counter for concurrent sign-ins with one key.
    fido = (
        Fido.filter_by(uuid=user.fido_uuid, credential_id=credential.id)
        .with_for_update()
        .populate_existing()
        .first()
    )
    if not fido or fido.user_id not in (None, user.id):
        raise ValueError("Unknown credential")
    verified = webauthn.verify_authentication_response(
        credential=credential,
        expected_challenge=challenge,
        expected_rp_id=RP_ID,
        expected_origin=URL,
        credential_public_key=base64url_to_bytes(fido.public_key),
        credential_current_sign_count=fido.sign_count,
        require_user_verification=admin,
    )
    fido.sign_count = verified.new_sign_count
    return credential.authenticator_attachment
