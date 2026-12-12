import tldextract
from flask import g
from flask import jsonify, request

from app import parallel_limiter
from app.alias_mailbox_utils import has_usable_default_mailbox
from app.alias_suffix import get_alias_suffixes
from app.api.alias_validation import alias_input_error
from app.api.base import api_bp, require_api_auth
from app.api.serializer import (
    get_alias_info_v2,
    serialize_alias_info_v2,
)
from app.config import MAX_NB_EMAIL_FREE_PLAN, ALIAS_LIMIT, DISABLE_TLDEXTRACT_FETCH
from app.db import Session
from app.errors import AliasInTrashError
from app.extensions import limiter
from app.log import LOG
from app.models import Alias, AliasUsedOn, AliasGeneratorEnum
from app.utils import convert_to_id


@api_bp.route("/alias/random/new", methods=["POST"])
@require_api_auth
@limiter.limit(ALIAS_LIMIT)
@parallel_limiter.lock(name="alias_creation")
def new_random_alias():
    """
    Create a new random alias
    Input:
        (Optional) note
    Output:
        201 if success

    """
    user = g.user
    if not user.can_create_new_alias():
        LOG.d("user %s cannot create new random alias", user)
        return (
            jsonify(
                error=f"You have reached the limitation of a free account with the maximum of "
                f"{MAX_NB_EMAIL_FREE_PLAN} aliases, please upgrade your plan to create more aliases"
            ),
            400,
        )

    if not has_usable_default_mailbox(user):
        return jsonify(
            error="Select an active default mailbox before creating an alias"
        ), 400

    data = request.get_json(silent=True)
    if data is None:
        data = {}
    if error := alias_input_error(data):
        return jsonify(error=error), 400
    note = data.get("note")

    alias = None

    # custom alias suggestion and suffix
    hostname = request.args.get("hostname")
    if hostname and len(hostname) > AliasUsedOn.hostname.type.length:
        return jsonify(error="Hostname too long"), 400
    if hostname and user.include_website_in_one_click_alias:
        LOG.d("Use %s to create new alias", hostname)
        # keep only the domain name of hostname, ignore TLD and subdomain
        # for ex www.groupon.com -> groupon
        if DISABLE_TLDEXTRACT_FETCH:
            # extract domain without fetching from the online database
            extractor = tldextract.TLDExtract(suffix_list_urls=())
            ext = extractor(hostname)
        else:
            ext = tldextract.extract(hostname)
        prefix_suggestion = ext.domain
        prefix_suggestion = convert_to_id(prefix_suggestion)

        suffixes = get_alias_suffixes(user)
        # use the first suffix
        suggested_alias = prefix_suggestion + suffixes[0].suffix

        alias = Alias.get_by(email=suggested_alias)

        # An address in the trash is still reserved but cannot receive mail.
        if alias and (alias.user_id != user.id or alias.is_trashed()):
            alias = None
        elif alias:
            # make sure alias was created for this website
            if AliasUsedOn.get_by(
                alias_id=alias.id, hostname=hostname, user_id=alias.user_id
            ):
                LOG.d("Use existing alias %s", alias)
            else:
                LOG.d("%s wasn't created for this website %s", alias, hostname)
                alias = None
        else:
            LOG.d("create new alias %s", suggested_alias)
            try:
                alias = Alias.create(
                    user_id=user.id,
                    email=suggested_alias,
                    note=note,
                    mailbox_id=user.default_mailbox_id,
                )
                LOG.i(f"User {user} created random alias {alias} via API")
            except AliasInTrashError:
                LOG.i("Alias %s is in trash", suggested_alias)
                alias = None

    if not alias:
        scheme = user.alias_generator
        mode = request.args.get("mode")
        if mode:
            if mode == "word":
                scheme = AliasGeneratorEnum.word.value
            elif mode == "uuid":
                scheme = AliasGeneratorEnum.uuid.value
            elif mode == "random_string":
                scheme = AliasGeneratorEnum.random_string.value
            else:
                LOG.i(
                    f"User {user} tried to create a random alias with invalid mode {mode}"
                )
                return jsonify(
                    error=f"{mode} must be either word, uuid or random_string"
                ), 400

        alias = Alias.create_new_random(user=user, scheme=scheme, note=note)
        LOG.i(f"User {user} created random alias {alias} via API")

    if hostname and not AliasUsedOn.get_by(alias_id=alias.id, hostname=hostname):
        AliasUsedOn.create(alias_id=alias.id, hostname=hostname, user_id=alias.user_id)
    Session.commit()

    return (
        jsonify(alias=alias.email, **serialize_alias_info_v2(get_alias_info_v2(alias))),
        201,
    )
