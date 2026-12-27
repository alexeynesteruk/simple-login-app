"""Offline tests for self-hosted key setup. Never use application key paths."""

import base64
from pathlib import Path
import shlex
import shutil
import subprocess
import sys

from cryptography.hazmat.primitives import serialization
import dkim
from jwcrypto import jwk
import pytest

from scripts import generate_keys


@pytest.fixture
def setup_env(tmp_path, monkeypatch):
    monkeypatch.setattr(generate_keys, "ROOT_DIR", tmp_path)
    monkeypatch.setenv("OPENID_PRIVATE_KEY_PATH", "auth/private.key")
    monkeypatch.setenv("OPENID_PUBLIC_KEY_PATH", "auth/public.key")
    monkeypatch.setenv("DKIM_PRIVATE_KEY_PATH", "signing/mail.key")
    monkeypatch.setenv("EMAIL_DOMAIN", "Example.org.")
    monkeypatch.setenv("GNUPGHOME", "gnupg")
    for name in ("DKIM_SELECTOR", "DKIM_KEY_SIZE"):
        monkeypatch.delenv(name, raising=False)
    return tmp_path


def test_generate_and_reuse_signing_keys(setup_env, monkeypatch, capsys):
    root = setup_env
    monkeypatch.setenv("DKIM_SELECTOR", " mail2026 ")
    generate_keys.generate_keys()
    output = capsys.readouterr().out
    assert "PRIVATE KEY" not in output
    label, dns_class, kind, *chunks = shlex.split(output.splitlines()[-1])
    assert label == "mail2026._domainkey.example.org."
    assert dns_class == "IN" and kind == "TXT"
    assert len(chunks) > 1 and all(len(chunk) <= 255 for chunk in chunks)
    record = "".join(chunks).encode()
    assert record.startswith(b"v=DKIM1; k=rsa; p=")
    public = serialization.load_pem_public_key(
        (root / "signing/mail.pub.key").read_bytes()
    )
    assert public.key_size == 2048
    assert public == serialization.load_der_public_key(
        base64.b64decode(record.split(b"p=")[1])
    )
    # Exercise the application's actual key consumers offline.
    message = b"From: alias@example.org\r\nSubject: Test\r\n\r\nBody\r\n"
    signature = dkim.sign(
        message,
        b"mail2026",
        b"example.org",
        (root / "signing/mail.key").read_bytes(),
    )
    assert dkim.verify(signature + message, dnsfunc=lambda *a, **kw: record)
    key = jwk.JWK.from_pem((root / "auth/private.key").read_bytes())
    assert key.has_private
    assert (
        key.thumbprint()
        == jwk.JWK.from_pem((root / "auth/public.key").read_bytes()).thumbprint()
    )

    assert (root / "gnupg").stat().st_mode & 0o777 == 0o700
    files = list(root.rglob("*.key"))
    assert len(files) == 4
    assert all(file.stat().st_mode & 0o777 == 0o600 for file in files)
    before = [file.stat().st_mtime_ns for file in files]
    generate_keys.generate_keys()
    assert [file.stat().st_mtime_ns for file in files] == before
    assert capsys.readouterr().out.strip() == output.splitlines()[-1]


def test_missing_public_key_recovered_without_rotation(setup_env, capsys):
    root = setup_env
    generate_keys.generate_keys()
    expected_dns = capsys.readouterr().out.splitlines()[-1]
    assert expected_dns.startswith("dkim._domainkey.example.org.")
    public = root / "signing/mail.pub.key"
    expected_key = public.read_bytes()
    public.unlink()
    generate_keys.generate_keys()
    assert public.read_bytes() == expected_key
    assert capsys.readouterr().out.splitlines()[-1] == expected_dns


def test_missing_dkim_private_key_stops_before_creating_openid(setup_env):
    path = setup_env / "signing/mail.pub.key"
    path.parent.mkdir()
    path.write_text("backup")
    with pytest.raises(ValueError, match="missing private key"):
        generate_keys.generate_keys()
    assert path.read_text() == "backup"
    assert not (setup_env / "auth").exists()
    assert not (setup_env / "signing/mail.key").exists()


def test_mismatched_key_pair_preserved(setup_env):
    generate_keys.generate_keys()
    public = setup_env / "signing/mail.pub.key"
    wrong = (setup_env / "auth/public.key").read_bytes()
    public.write_bytes(wrong)
    with pytest.raises(ValueError, match="does not match"):
        generate_keys.generate_keys()
    assert public.read_bytes() == wrong


@pytest.mark.parametrize(
    "name, value",
    [
        ("DKIM_SELECTOR", "first..second"),
        ("EMAIL_DOMAIN", "wrong name"),
        ("DKIM_KEY_SIZE", "1024"),
        ("OPENID_PRIVATE_KEY_PATH", "local_data/jwtRS256.key"),
        ("OPENID_PUBLIC_KEY_PATH", "auth/private.key"),
        ("DKIM_PRIVATE_KEY_PATH", "auth/public.key"),
        ("OPENID_PRIVATE_KEY_PATH", ""),
        ("GNUPGHOME", "auth/private.key"),
    ],
)
def test_reject_unsafe_config_without_writes(setup_env, monkeypatch, name, value):
    monkeypatch.setenv(name, value)
    with pytest.raises(ValueError):
        generate_keys.generate_keys()
    assert not list(setup_env.iterdir())


def test_refuses_symlink_targets(setup_env):
    link = setup_env / "auth/public.key"
    link.parent.mkdir()
    link.symlink_to(setup_env / "absent")
    with pytest.raises(ValueError, match="regular key file"):
        generate_keys.generate_keys()
    assert link.is_symlink()
    assert not (setup_env / "absent").exists()


def test_refuses_unsafe_permissions_without_changing_them(setup_env):
    home = setup_env / "gnupg"
    home.mkdir()
    home.chmod(0o755)
    with pytest.raises(ValueError, match="private directory"):
        generate_keys.generate_keys()
    assert home.stat().st_mode & 0o777 == 0o755
    home.chmod(0o700)
    key = setup_env / "auth/private.key"
    key.parent.mkdir()
    key.write_text("old key")
    key.chmod(0o644)
    with pytest.raises(ValueError, match="only to its owner"):
        generate_keys.generate_keys()
    assert key.stat().st_mode & 0o777 == 0o644
    assert key.read_text() == "old key"


def test_atomic_write_does_not_clobber_another_process_key(tmp_path):
    target = tmp_path / "new.key"
    target.write_bytes(b"existing")
    with pytest.raises(FileExistsError):
        generate_keys._write_new(target, b"replacement")
    assert target.read_bytes() == b"existing"
    assert list(tmp_path.iterdir()) == [target]


def test_config_file_and_environment_precedence(tmp_path):
    script = tmp_path / "scripts/generate_keys.py"
    script.parent.mkdir()
    shutil.copyfile(Path(generate_keys.__file__), script)
    config = tmp_path / "setup.env"
    config.write_text(
        "OPENID_PRIVATE_KEY_PATH=keys/private.key\n"
        "OPENID_PUBLIC_KEY_PATH=keys/public.key\n"
    )
    env = {"CONFIG": "setup.env", "OPENID_PUBLIC_KEY_PATH": "override.pub"}
    args = [sys.executable, str(script)]
    result = subprocess.run(
        args, cwd=script.parent, env=env, capture_output=True, text=True, check=True
    )
    assert (tmp_path / "keys/private.key").is_file()
    assert (tmp_path / "override.pub").is_file()
    assert not (tmp_path / "keys/public.key").exists()
    assert "TXT" not in result.stdout
    result = subprocess.run(
        args, cwd=script.parent, env={}, capture_output=True, text=True
    )
    assert result.returncode == 1 and "OPENID_PRIVATE_KEY_PATH" in result.stderr
    assert not (tmp_path / "local_data").exists()
