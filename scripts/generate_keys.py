#!/usr/bin/env python3
"""Prepare signing keys for self-hosting, without importing app.config."""

import argparse
import base64
import os
from pathlib import Path
import re
import stat
import sys
from tempfile import NamedTemporaryFile

from cryptography.exceptions import UnsupportedAlgorithm
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from dotenv import load_dotenv

ROOT_DIR = Path(__file__).resolve().parents[1]
DNS_LABEL = re.compile(r"[a-zA-Z0-9](?:[a-zA-Z0-9-]{0,61}[a-zA-Z0-9])?")


def _path(value: str) -> Path:
    # Resolve the directory, but retain a final symlink so we can reject it.
    path = ROOT_DIR / value
    return path.parent.resolve() / path.name


def _read_key(path: Path, *, private: bool) -> bytes | None:
    try:
        mode = path.lstat().st_mode
    except FileNotFoundError:
        return None
    if not stat.S_ISREG(mode):
        raise ValueError(f"Expected a regular key file at {path}")
    if private and mode & 0o077:
        raise ValueError(f"Private key {path} must be accessible only to its owner")
    return path.read_bytes()


def _write_new(path: Path, data: bytes) -> None:
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    # Publish complete files atomically. link() also refuses to overwrite a
    # key installed by another process since our initial checks.
    with NamedTemporaryFile(dir=path.parent) as tmp:
        tmp.write(data)
        tmp.flush()
        os.fsync(tmp.fileno())
        os.link(tmp.name, path)
    print(f"Generated {path}")


def _check_pair(private_path: Path, public_path: Path) -> rsa.RSAPrivateKey | None:
    private = _read_key(private_path, private=True)
    public = _read_key(public_path, private=False)
    if private is None:
        if public is not None:
            raise ValueError(f"Restore the missing private key at {private_path}")
        return None
    try:
        key = serialization.load_pem_private_key(private, password=None)
    except (TypeError, ValueError, UnsupportedAlgorithm):
        raise ValueError(
            f"Cannot read unencrypted private key {private_path}"
        ) from None
    if not isinstance(key, rsa.RSAPrivateKey):
        raise ValueError(f"Expected an RSA key at {private_path}")
    if public is not None:
        try:
            existing = serialization.load_pem_public_key(public)
        except (ValueError, UnsupportedAlgorithm):
            raise ValueError(f"Cannot read public key {public_path}") from None
        if existing != key.public_key():
            raise ValueError(f"Key pair does not match at {public_path}")
    return key


def _ensure_pair(
    private: Path, public: Path, size: int, key: rsa.RSAPrivateKey | None
) -> rsa.RSAPublicKey:
    if key is None:
        key = rsa.generate_private_key(public_exponent=65537, key_size=size)
        _write_new(
            private,
            key.private_bytes(
                serialization.Encoding.PEM,
                serialization.PrivateFormat.TraditionalOpenSSL,
                serialization.NoEncryption(),
            ),
        )
    elif key.key_size < 2048:
        print(f"Existing key {private} is under 2048 bits", file=sys.stderr)
    if not public.exists():
        _write_new(
            public,
            key.public_key().public_bytes(
                serialization.Encoding.PEM,
                serialization.PublicFormat.SubjectPublicKeyInfo,
            ),
        )
    return key.public_key()


def _dns_name() -> str:
    selector = os.getenv("DKIM_SELECTOR", "").strip() or "dkim"
    domain = os.getenv("EMAIL_DOMAIN", "").strip().lower().removesuffix(".")
    name = f"{selector}._domainkey.{domain}"
    if len(name) > 253 or not all(
        DNS_LABEL.fullmatch(label) for label in f"{selector}.{domain}".split(".")
    ):
        raise ValueError("Check DKIM_SELECTOR and EMAIL_DOMAIN for a valid DNS name")
    return name


def _dns_record(name: str, key: rsa.RSAPublicKey) -> str:
    der = key.public_bytes(
        serialization.Encoding.DER, serialization.PublicFormat.SubjectPublicKeyInfo
    )
    txt = "v=DKIM1; k=rsa; p=" + base64.b64encode(der).decode("ascii")
    # Each DNS character string can carry at most 255 bytes.
    chunks = " ".join(f'"{txt[i : i + 255]}"' for i in range(0, len(txt), 255))
    return f"{name}. IN TXT {chunks}"


def generate_keys() -> None:
    # The app's fallback paths contain public test fixtures in this fork.
    # Never silently adopt those as a self-hosted installation's identity.
    private = os.getenv("OPENID_PRIVATE_KEY_PATH")
    public = os.getenv("OPENID_PUBLIC_KEY_PATH")
    if not private or not public:
        raise ValueError("Set OPENID_PRIVATE_KEY_PATH and OPENID_PUBLIC_KEY_PATH")
    pairs = [(_path(private), _path(public), 2048)]
    dns_name = None
    if "DKIM_PRIVATE_KEY_PATH" in os.environ:
        if not os.environ["DKIM_PRIVATE_KEY_PATH"]:
            raise ValueError(
                "Set DKIM_PRIVATE_KEY_PATH or remove it from the environment"
            )
        dkim = _path(os.environ["DKIM_PRIVATE_KEY_PATH"])
        size = os.getenv("DKIM_KEY_SIZE", "2048")
        if size not in {"2048", "3072", "4096"}:
            raise ValueError("DKIM_KEY_SIZE must be 2048, 3072 or 4096")
        pairs.append((dkim, dkim.with_suffix(".pub.key"), int(size)))
        dns_name = _dns_name()

    paths = [path for private, public, _ in pairs for path in (private, public)]
    if any(ROOT_DIR / "local_data" in path.parents for path in paths):
        raise ValueError("Use dedicated signing key paths outside local_data")
    if len(set(paths)) != len(paths):
        raise ValueError("The signing key paths must all be distinct")

    # Check both existing pairs before creating anything.
    keys = [_check_pair(private, public) for private, public, _ in pairs]
    if os.getenv("GNUPGHOME"):
        home = _path(os.environ["GNUPGHOME"])
        if home in paths:
            raise ValueError("GNUPGHOME must be a separate directory")
        home.mkdir(mode=0o700, parents=True, exist_ok=True)
        mode = home.lstat().st_mode
        if not stat.S_ISDIR(mode) or mode & 0o077:
            raise ValueError(f"GNUPGHOME must be a private directory (0700) at {home}")

    _ensure_pair(*pairs[0], keys[0])
    if dns_name is not None:
        print(_dns_record(dns_name, _ensure_pair(*pairs[1], keys[1])))


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.parse_args()
    try:
        config = os.getenv("CONFIG")
        if config and not (ROOT_DIR / config).is_file():
            raise ValueError(f"Cannot find CONFIG file {config}")
        load_dotenv(ROOT_DIR / (config or ".env"))
        generate_keys()
    except (OSError, ValueError) as error:
        print(f"Key setup failed. {error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
