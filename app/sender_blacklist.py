from __future__ import annotations

import re

from cachetools import TTLCache, cached

from app.db import Session
from app.log import LOG
from app.models import ForbiddenEnvelopeSender
from app.regex_utils import regex_search


# Cache enabled patterns to avoid a DB query per inbound email.
#
# TTL: keep changes reasonably fresh while avoiding hammering the DB.
# Memory: cachetools.TTLCache is an in-process dict with an upper bound (maxsize).
_GLOBAL_PATTERNS_CACHE = TTLCache(maxsize=128, ttl=300)
_USER_PATTERNS_CACHE = TTLCache(maxsize=128, ttl=300)


def domain_pattern(domain: str) -> str:
    """New-contact rules match the domain on either candidate, never subdomains."""
    return rf"(?i)@{re.escape(domain)}\.?$"


def pattern_domain(pattern: str) -> str | None:
    """Only expose a domain label for the exact literal form generated above."""
    if not pattern.startswith("(?i)@") or not pattern.endswith(r"\.?$"):
        return None
    domain = pattern.removeprefix("(?i)@").removesuffix(r"\.?$").replace("\\", "")
    if re.fullmatch(r"[a-z0-9.-]+", domain) and domain_pattern(domain) == pattern:
        return domain
    return None


def invalidate_sender_patterns(user_id: int) -> None:
    # Other processes, including the mail service, refresh at the normal TTL.
    _USER_PATTERNS_CACHE.pop(_get_enabled_user_patterns.cache_key(user_id), None)


@cached(cache=_GLOBAL_PATTERNS_CACHE)
def _get_enabled_global_patterns() -> list[str]:
    return [
        r.pattern
        for r in Session.query(ForbiddenEnvelopeSender)
        .filter(
            ForbiddenEnvelopeSender.enabled.is_(True),
            ForbiddenEnvelopeSender.user_id.is_(None),
        )
        .order_by(ForbiddenEnvelopeSender.id.asc())
        .all()
    ]


# Per-user cache: avoid a DB query per email per user, but cap memory via maxsize.
@cached(cache=_USER_PATTERNS_CACHE)
def _get_enabled_user_patterns(user_id: int) -> list[str]:
    return [
        r.pattern
        for r in Session.query(ForbiddenEnvelopeSender)
        .filter(
            ForbiddenEnvelopeSender.enabled.is_(True),
            ForbiddenEnvelopeSender.user_id == user_id,
        )
        .order_by(ForbiddenEnvelopeSender.id.asc())
        .all()
    ]


def is_sender_blocked_for_user(user_id: int | None, candidates: list[str]) -> bool:
    """Return True if any candidate sender string matches:

    - the global sender blacklist (user_id is NULL), OR
    - the given user's sender blacklist (user_id matches)

    Typical candidates:
      - SMTP envelope MAIL FROM
      - parsed header From address
    """

    patterns: list[str] = []
    patterns.extend(_get_enabled_global_patterns())
    if user_id is not None:
        patterns.extend(_get_enabled_user_patterns(int(user_id)))

    if not patterns:
        return False

    for candidate in candidates:
        if not candidate:
            continue
        # Ignore bounce/null reverse-path
        if candidate == "<>":
            continue

        for pattern in patterns:
            try:
                # Search semantics (like re.search): patterns anchor themselves
                # with ^/$ where needed, e.g. "@domain\.com$". The admin and
                # user help texts document exactly this style.
                if regex_search(pattern, candidate):
                    return True
            except Exception:
                # Never crash the SMTP handler because of a bad regex.
                # (Global or user entry — both are user-provided.)
                LOG.exception(
                    "Sender blacklist regex failed: user_id=%s pattern=%s candidate=%s",
                    user_id,
                    pattern,
                    candidate,
                )

    return False
