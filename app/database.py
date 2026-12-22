from functools import cache

from sqlalchemy import create_engine, text
from sqlalchemy.engine import Engine, URL
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker

from app import config


#========================
#Database Configuration
#========================

def get_database_url() -> URL:
    """Validate current settings only when a database URL is requested."""
    config.validate_database_config()
    return URL.create(
        drivername="mysql+pymysql",
        username=config.DB_USER,
        password=config.DB_PASSWORD,
        host=config.DB_HOST,
        port=int(config.DB_PORT),
        database=config.DB_NAME,
        query={"charset": "utf8mb4"}
    )


@cache
def get_engine() -> Engine:
    """Reuse the application connection pool after first use."""
    return create_engine(
        get_database_url(),
        pool_pre_ping=True,
        pool_recycle=1800,
        pool_size=5,
        max_overflow=10,
        echo=False
    )


@cache
def get_session_factory() -> sessionmaker[Session]:
    """Bind sessions to the application engine on demand."""
    return sessionmaker(
        bind=get_engine(),
        autoflush=False,
        expire_on_commit=False
    )


def __getattr__(name: str) -> Engine | URL | sessionmaker[Session]:
    """Keep existing module attributes available to callers on demand."""
    if name == "engine":
        return get_engine()
    if name == "DATABASE_URL":
        return get_database_url()
    if name == "SessionLocal":
        return get_session_factory()
    raise AttributeError(name)


#========================
#ORM Base Class
#========================

#All future SQLAlchemy database models will inherit from Base
class Base(DeclarativeBase):
    pass


#========================
#Database Connectivity
#========================

def check_connection() -> bool:
    """
    Verify that Python can establish a connection to MySQL.

    Returns True if the database responds successfully.
    Database connection errors are propagated to the caller.
    """

    #Acquire a connection and automatically release it
    #back to the connection pool when the block finishes
    with get_engine().connect() as connection:

        #Execute a lightweight query to verify connectivity
        result = connection.execute(text("SELECT 1"))

        return result.scalar_one() == 1
