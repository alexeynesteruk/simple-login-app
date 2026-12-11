import arrow
from sqlalchemy.sql import text

from app.db import Session
from app.log import LOG


def cleanup_expired_oauth_tokens(oldest_allowed: arrow.Arrow):
    LOG.i(f"Deleting oauth_token entries with expired older than {oldest_allowed}")
    sql = text(
        "DELETE FROM oauth_token WHERE expired IS NOT NULL AND expired < :expire_time"
    )
    # MySQL DATETIME columns store naive UTC; PyMySQL would otherwise bind
    # an aware local datetime by wall-clock, shifting the cutoff.
    expire_time = oldest_allowed.to("utc").naive
    res = Session.execute(sql, {"expire_time": expire_time}).rowcount
    LOG.i(f"Deleted {res} expired oauth_token entries")
    Session.commit()
