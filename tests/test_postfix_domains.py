import importlib.util
from pathlib import Path
from unittest.mock import MagicMock

import pytest


@pytest.fixture
def routes(tmp_path):
    source = Path(__file__).parents[1] / "deploy/vm-alpha/sync-mail-domains.py"
    spec = importlib.util.spec_from_file_location("sl_mail_domains", source)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    module.MAP = tmp_path / "sl-domains"
    module.CREDENTIAL = tmp_path / "password"
    module.CREDENTIAL.write_text("test-only\n")
    return module


@pytest.mark.parametrize(
    "bad",
    ["example.org smtp:elsewhere", ".extra", "a..com", "local", "-bad.org", "a\nb.net"],
)
def test_rejects_unsafe_domain_names(routes, bad):
    with pytest.raises(ValueError):
        routes.normalize(bad)


def test_verified_domains_use_tls_and_the_primary_route(routes, monkeypatch):
    db = MagicMock()
    connect = MagicMock(return_value=db)
    monkeypatch.setattr(routes.pymysql, "connect", connect)
    cur = db.cursor.return_value.__enter__.return_value
    cur.fetchone.return_value = ("Ssl_cipher", "TLS_AES_128_GCM_SHA256")
    cur.fetchall.return_value = [("EXAMPLE.org",), ("bücher.example",)]
    assert routes.load_domains() == {
        routes.DOMAIN,
        "example.org",
        "xn--bcher-kva.example",
    }
    assert connect.call_args.kwargs["ssl_verify_identity"] is True
    assert connect.call_args.kwargs["ssl_verify_cert"] is True
    cur.execute.assert_called_with(
        "SELECT domain FROM custom_domain WHERE verified = TRUE"
    )
    db.close.assert_called_once()


def test_connection_without_tls_cannot_change_routes(routes, monkeypatch):
    db = MagicMock()
    monkeypatch.setattr(routes.pymysql, "connect", MagicMock(return_value=db))
    cur = db.cursor.return_value.__enter__.return_value
    cur.fetchone.return_value = ("Ssl_cipher", "")
    with pytest.raises(RuntimeError, match="TLS"):
        routes.load_domains()
    cur.fetchall.assert_not_called()
    db.close.assert_called_once()


def test_failed_validation_keeps_the_active_map(routes, monkeypatch):
    routes.MAP.write_text("old routes")
    output = routes.MAP.with_suffix(".db")
    output.write_bytes(b"old database")

    def compile_table(args, check):
        assert args[0] == "postmap" and check
        path = Path(args[1].removeprefix("hash:"))
        path.with_suffix(".db").write_bytes(b"new database")

    process = MagicMock()
    monkeypatch.setattr(routes, "subprocess", process)
    process.run.side_effect = compile_table
    process.check_output.return_value = "wrong route"
    with pytest.raises(RuntimeError):
        routes.publish({routes.DOMAIN})
    assert output.read_bytes() == b"old database"
    assert routes.MAP.read_text() == "old routes"
    process.check_output.return_value = routes.TRANSPORT
    routes.publish({routes.DOMAIN})
    assert output.read_bytes() == b"new database"
    assert routes.MAP.read_text() == f"{routes.DOMAIN} {routes.TRANSPORT}\n"
    routes.publish({routes.DOMAIN})
    assert process.run.call_count == 2
