from app.models import BlockedDomain


def is_domain_blocked(user_id: int, domain: str) -> bool:
    """Match the envelope domain exactly, including older rules saved with a root dot."""
    if not domain or domain == "<>":
        return False
    domain = domain.lower().removesuffix(".")
    return (
        BlockedDomain.filter(
            BlockedDomain.user_id == user_id,
            BlockedDomain.domain.in_((domain, domain + ".")),
        ).first()
        is not None
    )
