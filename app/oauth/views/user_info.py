from flask import jsonify, request
from flask_cors import cross_origin

from app.db import Session
from app.log import LOG
from app.models import ClientUser, OauthToken
from app.oauth.base import oauth_bp


@oauth_bp.route("/user_info")
@oauth_bp.route("/me")
@oauth_bp.route("/userinfo")
@cross_origin()
def user_info():
    """
    Call by client to get user information
    Usually bearer token is used.
    """
    from_query_string = False
    if "AUTHORIZATION" in request.headers:
        access_token = request.headers["AUTHORIZATION"].replace("Bearer ", "")
    else:
        # deprecated, cf RFC 6750 §2.3: the token ends up in logs, referrers and
        # browser history. Kept until the remaining clients have migrated.
        access_token = request.args.get("access_token")
        from_query_string = access_token is not None

    if not access_token:
        return jsonify(error="Invalid access token"), 400

    oauth_token: OauthToken = OauthToken.get_by(access_token=access_token)
    if not oauth_token:
        return jsonify(error="Invalid access token"), 400

    if from_query_string:
        LOG.w(
            "deprecated: bearer token passed in query string, client %s",
            oauth_token.client_id,
        )

    if oauth_token.is_expired():
        LOG.d("delete expired oauth token %s", oauth_token.id)
        OauthToken.delete(oauth_token.id)
        Session.commit()
        return jsonify(error="Expired access token"), 400

    client_user = ClientUser.get_by(
        client_id=oauth_token.client_id, user_id=oauth_token.user_id
    )
    if not client_user:
        # A token may outlive the grant, for example after an alias cascade.
        OauthToken.delete(oauth_token.id, commit=True)
        return jsonify(error="Invalid access token"), 400

    return jsonify(client_user.get_user_info())
