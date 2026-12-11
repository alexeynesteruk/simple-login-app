import sqlalchemy
from sqlalchemy import create_engine
from sqlalchemy.orm import scoped_session
from sqlalchemy.orm import sessionmaker

from app import config


engine = create_engine(
    config.DB_URI,
    connect_args={"charset": "utf8mb4"},
    # Explicit, small pool: the managed MySQL instance is shared with other
    # schemas and connection budgets are tight (see docs/fork-and-deployment.md).
    pool_size=3,
    max_overflow=5,
    pool_timeout=30,
    # Test pooled connections on checkout so a connection dropped while idle
    # (DB restart, failover) is replaced instead of failing a request.
    pool_pre_ping=True,
)

# Bind to the engine rather than one long-lived Connection: a shared Connection
# can get stuck holding a dead DBAPI connection after a disconnect, failing every
# later query with "'NoneType' object has no attribute 'cursor'".
Session = scoped_session(sessionmaker(bind=engine))

# Session is actually a proxy, more info on
# https://docs.sqlalchemy.org/en/14/orm/contextual.html?highlight=scoped_session#implicit-method-access
Session: sqlalchemy.orm.Session
