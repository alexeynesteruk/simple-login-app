import pytest

from app.db import Session
from app.models import ApiKey, Metric2
from tests.utils import create_new_user


@pytest.mark.parametrize("other", ["aBc", "Abc ", "Ábc"])
def test_api_keys_only_match_the_exact_value(flask_client, other):
    key = ApiKey.create(user_id=create_new_user().id)
    key.code = "Abc"
    Session.flush()
    assert ApiKey.get_by(code=other) is None
    assert ApiKey.get_by(code="Abc") is key


def test_mysql_preserves_postgres_double_precision(flask_client):
    metric = Metric2.create(nb_user=16_777_217, flush=True)
    Session.refresh(metric)
    assert metric.nb_user == 16_777_217
