import tldextract
from flask import jsonify, request, g

from app.alias_suffix import get_alias_suffixes
from app.api.base import api_bp, require_api_auth
from app.config import DISABLE_TLDEXTRACT_FETCH
from app.db import Session
from app.log import LOG
from app.models import AliasUsedOn, Alias
from app.utils import convert_to_id


def _get_options():
    user = g.user
    hostname = request.args.get("hostname")
    options = {
        "can_create": user.can_create_new_alias(),
        "prefix_suggestion": "",
    }

    if hostname:
        # Prefer the most recently used address that is still outside the trash.
        alias = (
            Session.query(Alias)
            .join(AliasUsedOn, AliasUsedOn.alias_id == Alias.id)
            .filter(
                Alias.user_id == user.id,
                Alias.delete_on.is_(None),
                AliasUsedOn.hostname == hostname,
            )
            .order_by(AliasUsedOn.created_at.desc(), AliasUsedOn.id.desc())
            .first()
        )
        if alias:
            LOG.d("found alias %s %s %s", alias, hostname, user)
            options["recommendation"] = {"alias": alias.email, "hostname": hostname}

        if DISABLE_TLDEXTRACT_FETCH:
            extractor = tldextract.TLDExtract(suffix_list_urls=())
            ext = extractor(hostname)
        else:
            ext = tldextract.extract(hostname)
        options["prefix_suggestion"] = convert_to_id(ext.domain)

    return options, get_alias_suffixes(user)


@api_bp.route("/v4/alias/options")
@require_api_auth
def options_v4():
    """
    Return what options user has when creating new alias.
    Same as v3 but return time-based signed-suffix in addition to suffix. To be used with /v2/alias/custom/new
    Input:
        a valid api-key in "Authentication" header and
        optional "hostname" in args
    Output: cf README
        can_create: bool
        suffixes: [[suffix, signed_suffix]]
        prefix_suggestion: str
        recommendation: Optional dict
            alias: str
            hostname: str


    """
    ret, suffixes = _get_options()
    # custom domain should be put first
    ret["suffixes"] = list([suffix.suffix, suffix.signed_suffix] for suffix in suffixes)

    return jsonify(ret)


@api_bp.route("/v5/alias/options")
@require_api_auth
def options_v5():
    """
    Return what options user has when creating new alias.
    Same as v4 but uses a better format. To be used with /v2/alias/custom/new
    Input:
        a valid api-key in "Authentication" header and
        optional "hostname" in args
    Output: cf README
        can_create: bool
        suffixes: [
            {
                suffix: "suffix",
                signed_suffix: "signed_suffix",
                is_custom: true,
                is_premium: false
            }
        ]
        prefix_suggestion: str
        recommendation: Optional dict
            alias: str
            hostname: str


    """
    ret, suffixes = _get_options()
    # custom domain should be put first
    ret["suffixes"] = [
        {
            "suffix": suffix.suffix,
            "signed_suffix": suffix.signed_suffix,
            "is_custom": suffix.is_custom,
            "is_premium": suffix.is_premium,
        }
        for suffix in suffixes
    ]

    return jsonify(ret)
