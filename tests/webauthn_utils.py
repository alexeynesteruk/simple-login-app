"""Create disposable WebAuthn test credentials in the format sent by webauthn.js."""

import base64
import hashlib
import json
import re
import secrets
import uuid

import cbor2
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.asymmetric import ec

from app.config import RP_ID, URL


def _encode(value):
    return base64.urlsafe_b64encode(value).decode().rstrip("=")


def options_from_page(response):
    assert response.status_code == 200
    options = re.search(r"JSON\.parse\('([^']*challenge[^']*)'\)", response.text)
    assert options
    return json.loads(options[1])


class SecurityKey:
    """A local, temporary credential for exercising the real server verifier."""

    def __init__(self):
        self._private_key = ec.generate_private_key(ec.SECP256R1())
        numbers = self._private_key.public_key().public_numbers()
        self._cose = cbor2.dumps(
            {1: 2, 3: -7, -1: 1, -2: numbers.x.to_bytes(32), -3: numbers.y.to_bytes(32)}
        )
        self._raw_id = secrets.token_bytes(32)
        self.aaguid = uuid.uuid4()
        self.credential_id = _encode(self._raw_id)
        self.public_key = _encode(self._cose)

    def _credential(self):
        return {
            "id": self.credential_id,
            "rawId": self.credential_id,
            "type": "public-key",
            "authenticatorAttachment": "cross-platform",
        }

    def registration(self, challenge):
        client_data = json.dumps(
            {"type": "webauthn.create", "challenge": challenge, "origin": URL}
        ).encode()
        auth_data = (
            hashlib.sha256(RP_ID.encode()).digest()
            + b"\x41"  # User present with attested credential data
            + (0).to_bytes(4)
            + self.aaguid.bytes
            + len(self._raw_id).to_bytes(2)
            + self._raw_id
            + self._cose
        )
        attestation = cbor2.dumps({"fmt": "none", "attStmt": {}, "authData": auth_data})
        return json.dumps(
            {
                **self._credential(),
                "attObj": _encode(attestation),
                "clientData": _encode(client_data),
                "transports": ["usb", "nfc"],
            }
        )

    def assertion(self, challenge, count, *, user_verified=False):
        client_data = json.dumps(
            {"type": "webauthn.get", "challenge": challenge, "origin": URL}
        ).encode()
        auth_data = (
            hashlib.sha256(RP_ID.encode()).digest()
            + (b"\x05" if user_verified else b"\x01")
            + count.to_bytes(4)
        )
        signature = self._private_key.sign(
            auth_data + hashlib.sha256(client_data).digest(), ec.ECDSA(hashes.SHA256())
        )
        return json.dumps(
            {
                **self._credential(),
                "authData": base64.urlsafe_b64encode(auth_data).decode(),
                "clientData": base64.urlsafe_b64encode(client_data).decode(),
                "signature": signature.hex(),
            }
        )
