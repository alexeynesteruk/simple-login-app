# Set up signing keys for self-hosting

Run [the key generator](../scripts/generate_keys.py) once before starting a
new installation. It creates missing RSA signing keys, prints the public DKIM
record and optionally creates the GnuPG home directory. The app does not run
it on startup. It never rotates keys or changes DNS.

**Use dedicated OpenID keys.** The default files under `local_data/` are public
development fixtures. Anyone with the repository has their private material.
The generator requires both OpenID paths outside that directory. If a live
instance still relies on the defaults, plan a separate rotation with clients
that verify its ID tokens. Changing the signing key affects existing tokens.

## New installation

Choose a private, persistent directory outside the checkout. Run the generator
as the account that will own the keys. For example, if the account can write
to `/srv/simplelogin-private`, include these settings in the protected app
configuration file. Replace the example domain and selector with yours.

```dotenv
OPENID_PRIVATE_KEY_PATH=/srv/simplelogin-private/openid.key
OPENID_PUBLIC_KEY_PATH=/srv/simplelogin-private/openid.key.pub
GNUPGHOME=/srv/simplelogin-private/pgp
DKIM_PRIVATE_KEY_PATH=/srv/simplelogin-private/dkim.key
DKIM_SELECTOR=mail2026
EMAIL_DOMAIN=example.org
```

Run from the repository root with the path to that file.

```bash
CONFIG=/etc/simplelogin/simplelogin.env uv run --locked python scripts/generate_keys.py
```

The script reads `CONFIG` or the project's `.env`. Exported variables take
precedence. Relative paths start at the project root. In Docker, make the
same paths available inside the setup and service containers. Mount signing
files read-only for the services and keep the GnuPG directory writable. Keep
the keys out of the image, Git and build context. Include them in encrypted
backups.

## Publish DKIM

The example creates `dkim.key` and `dkim.pub.key` and prints one TXT record
for `mail2026._domainkey.example.org.`. Copy the quoted chunks as one record
in a DNS zone file. For a DNS form that accepts plain text, join their contents
without quotes or spaces between chunks. Keep the spaces inside the value.
Publish the public record only.

The selector defaults to `dkim`. Omit `DKIM_PRIVATE_KEY_PATH` entirely to
skip DKIM setup. New keys default to 2048 bits. `DKIM_KEY_SIZE` accepts 2048,
3072 or 4096 for new DKIM keys. Existing keys retain their current size.

## Rerun or recover

- A matching pair stays unchanged. If only the public file is missing, the
  script derives it again from the existing private key.
- A missing private key beside an existing public file, a mismatched pair or
  an unreadable key stops setup. Restore the matching files from backup.
- New key files have mode `0600`. Existing private keys must be accessible
  only to their owner. Key files must be regular files. The script refuses
  symlinks and leaves existing permissions unchanged.
- If set, `GNUPGHOME` must be a private directory. The script creates it with
  mode `0700` if absent. It does not generate a PGP identity.
