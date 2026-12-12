#!/usr/bin/python3
"""Publish the verified SimpleLogin domains as a single local Postfix table."""

import os
import re
import subprocess
from pathlib import Path
from tempfile import TemporaryDirectory

import pymysql

MAP = Path("/etc/postfix/sl-domains")
CREDENTIAL = Path("/etc/simplelogin-postfix/mysql.password")
DOMAIN = "31415926.xyz"
TRANSPORT = "smtp:[127.0.0.1]:20381"
LABEL = re.compile(r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?")


def normalize(name):
    domain = name.encode("idna").decode("ascii").lower()
    labels = domain.split(".")
    if (
        len(domain) > 253
        or len(labels) < 2
        or not all(LABEL.fullmatch(label) for label in labels)
    ):
        raise ValueError("Unexpected domain in verified domain list")
    return domain


def load_domains():
    db = pymysql.connect(
        host="MySQL_Endpoint_Server",
        user="sl_postfix",
        password=CREDENTIAL.read_text().strip(),
        database="simplelogin",
        connect_timeout=6,
        read_timeout=10,
        ssl_ca="/etc/ssl/oci-mysql-ca.pem",
        ssl_verify_cert=True,
        ssl_verify_identity=True,
    )
    try:
        with db.cursor() as cur:
            cur.execute("SHOW SESSION STATUS LIKE 'Ssl_cipher'")
            if not cur.fetchone()[1]:
                raise RuntimeError("The database connection requires TLS")
            cur.execute("SELECT domain FROM custom_domain WHERE verified = TRUE")
            return {DOMAIN, *(normalize(row[0]) for row in cur.fetchall())}
    finally:
        db.close()


def publish(domains):
    content = "".join(f"{d} {TRANSPORT}\n" for d in sorted(domains))
    output = MAP.with_suffix(".db")
    if MAP.exists() and output.exists() and MAP.read_text() == content:
        return
    with TemporaryDirectory(dir=MAP.parent) as directory:
        path = Path(directory) / MAP.name
        path.write_text(content)
        table = f"hash:{path}"
        subprocess.run(["postmap", table], check=True)
        for domain in domains:
            value = subprocess.check_output(["postmap", "-q", domain, table], text=True)
            if value.strip() != TRANSPORT:
                raise RuntimeError("Transport map verification failed")
        new_db = path.with_suffix(".db")
        new_db.chmod(0o644)
        path.chmod(0o644)
        os.replace(new_db, output)
        os.replace(path, MAP)


if __name__ == "__main__":
    publish(load_domains())
