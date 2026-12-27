from flask import url_for

from app.db import Session
from app.models import AuthorizationCode, Client, ClientUser, OauthToken
from tests.utils import create_new_user, login, random_string


def _grant(user):
    client = Client.create_new(random_string(), user.id)
    Session.flush()
    grant = ClientUser.create(client_id=client.id, user_id=user.id)
    code = AuthorizationCode.create(
        client_id=client.id, user_id=user.id, code=random_string(), response_type="code"
    )
    Session.commit()
    return grant, {
        "client_id": client.oauth_client_id,
        "client_secret": client.oauth_client_secret,
        "grant_type": "authorization_code",
        "code": code.code,
    }


def test_dashboard_disconnect_invalidates_codes_and_tokens(flask_client):
    user = login(flask_client)
    grant, data = _grant(user)
    other_grant, other_data = _grant(user)
    token = random_string(40)
    OauthToken.create(
        client_id=grant.client_id, user_id=user.id, access_token=token, commit=True
    )

    response = flask_client.post(
        url_for("dashboard.app_route"), data={"client-user-id": grant.id}
    )

    assert response.status_code == 302
    assert AuthorizationCode.get_by(code=data["code"]) is None
    assert OauthToken.get_by(access_token=token) is None
    assert AuthorizationCode.get_by(code=other_data["code"]) is not None
    assert ClientUser.get(other_grant.id) is not None


def test_exchange_after_grant_removal_does_not_save_a_token(flask_client):
    grant, data = _grant(create_new_user())
    client_id = grant.client_id
    ClientUser.delete(grant.id, commit=True)

    response = flask_client.post(url_for("oauth.token"), data=data)

    assert response.status_code == 400
    assert AuthorizationCode.get_by(code=data["code"]) is None
    assert OauthToken.get_by(client_id=client_id) is None


def test_userinfo_requires_an_existing_grant(flask_client):
    user = create_new_user()
    grant, _ = _grant(user)
    client_id = grant.client_id
    token = random_string(40)
    OauthToken.create(client_id=client_id, user_id=user.id, access_token=token)
    ClientUser.delete(grant.id, commit=True)

    response = flask_client.get(
        url_for("oauth.user_info"), headers={"Authorization": f"Bearer {token}"}
    )

    assert response.status_code == 400
    assert response.get_json() == {"error": "Invalid access token"}
    assert ClientUser.get_by(client_id=client_id, user_id=user.id) is None
    assert OauthToken.get_by(access_token=token) is None


def test_missing_bearer_token_never_matches_a_null_token_row(flask_client):
    grant, _ = _grant(create_new_user())
    OauthToken.create(
        client_id=grant.client_id, user_id=grant.user_id, access_token=None, commit=True
    )
    response = flask_client.get(url_for("oauth.user_info"))
    assert response.status_code == 400
    assert response.get_json() == {"error": "Invalid access token"}


def test_authorization_code_can_only_be_exchanged_once(flask_client):
    grant, data = _grant(create_new_user())
    client_id = grant.client_id
    first = flask_client.post(url_for("oauth.token"), data=data)
    second = flask_client.post(url_for("oauth.token"), data=data)
    assert first.status_code == 200
    assert second.status_code == 400
    assert OauthToken.filter_by(client_id=client_id).count() == 1
