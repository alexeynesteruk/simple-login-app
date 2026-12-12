"""DB_URI normalization: any mysql:// spelling becomes mysql+pymysql://
with host/password/query preserved (see app/config.py::_mysql_uri)."""

import pytest
from sqlalchemy import create_engine, make_url, text

from app import config

# (DB_URI, expected SQLAlchemy URI)
URIS = [
    (
        "mysql://user:password@host:3306/dbname",
        "mysql+pymysql://user:password@host:3306/dbname",
    ),
    (
        "mysql+pymysql://user:password@host:3306/dbname",
        "mysql+pymysql://user:password@host:3306/dbname",
    ),
    (
        "mysql+mysqldb://user:password@host:3306/dbname",
        "mysql+pymysql://user:password@host:3306/dbname",
    ),
    (
        "MySQL://user:password@host:3306/dbname",
        "mysql+pymysql://user:password@host:3306/dbname",
    ),
    # no port, no password
    ("mysql://user@host/dbname", "mysql+pymysql://user@host/dbname"),
    # url-encoded password, TLS + timeout query parameters preserved
    (
        "mysql://user:p%40ss%3Aw%2Frd@host:3306/dbname?ssl_ca=/etc/ssl/ca.pem&ssl_check_hostname=true&connect_timeout=5",
        "mysql+pymysql://user:p%40ss%3Aw%2Frd@host:3306/dbname?ssl_ca=/etc/ssl/ca.pem&ssl_check_hostname=true&connect_timeout=5",
    ),
    # IPv6 host
    (
        "mysql://user:password@[::1]:3306/dbname",
        "mysql+pymysql://user:password@[::1]:3306/dbname",
    ),
]


@pytest.mark.parametrize("db_uri,expected", URIS)
def test_mysql_uri_normalization(db_uri, expected):
    from app.config import _mysql_uri

    assert _mysql_uri(db_uri) == expected


@pytest.mark.parametrize(
    "uri", ["postgresql://user:secret@host/db", "host/db", "mysql://"]
)
def test_invalid_database_uri_is_rejected_without_echoing_credentials(uri):
    with pytest.raises(ValueError, match="DB_URI must be a MySQL URL") as exc:
        config._mysql_uri(uri)
    assert uri not in str(exc.value)


@pytest.mark.parametrize("db_uri,expected", URIS)
def test_sqlalchemy_uri_keeps_every_component(db_uri, expected):
    from app.config import _mysql_uri

    url = make_url(_mysql_uri(db_uri))
    exp = make_url(expected)
    assert url.drivername == "mysql+pymysql"
    assert url.username == exp.username
    assert url.password == exp.password
    assert url.host == exp.host
    assert url.port == exp.port
    assert url.database == exp.database
    assert url.query == exp.query


@pytest.mark.parametrize("scheme", ["mysql", "mysql+pymysql", "mysql+mysqldb"])
def test_connect_with_each_scheme(scheme):
    # the test DB_URI points at the local MySQL test container
    rest = config.RAW_DB_URI.split("://", 1)[1]
    db_uri = f"{scheme}://{rest}"

    from app.config import _mysql_uri

    engine = create_engine(_mysql_uri(db_uri))
    try:
        with engine.connect() as conn:
            assert conn.execute(text("SELECT 1")).scalar() == 1
    finally:
        engine.dispose()
