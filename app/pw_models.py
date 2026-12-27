import bcrypt
import sqlalchemy as sa
import unicodedata
from werkzeug.security import check_password_hash, generate_password_hash

_NORMALIZATION_FORM = "NFKC"
# bcrypt cost factor. Tests lower it (see tests/conftest.py) since hashing at
# the default cost takes ~200ms and dominates the test suite runtime.
BCRYPT_ROUNDS = 12


class PasswordOracle:
    password = sa.Column(sa.String(128), nullable=True)

    def set_password(self, password):
        password = unicodedata.normalize(_NORMALIZATION_FORM, password)
        # Forms accept up to 100 characters. bcrypt's limit is 72 *bytes*.
        # Werkzeug's PBKDF2 format fits our 128-character database column.
        if len(password.encode()) > 72:
            self.password = generate_password_hash(password, method="pbkdf2:sha256")
            return
        salt = bcrypt.gensalt(rounds=BCRYPT_ROUNDS)
        self.password = bcrypt.hashpw(password.encode(), salt).decode()

    def check_password(self, password) -> bool:
        if not self.password or not isinstance(password, str):
            return False

        password = unicodedata.normalize(_NORMALIZATION_FORM, password)
        if self.password.startswith("pbkdf2:"):
            return check_password_hash(self.password, password)
        # bcrypt before v5 silently truncated long inputs. Existing hashes
        # must remain verifiable until the user changes their password.
        return bcrypt.checkpw(password.encode()[:72], self.password.encode())
