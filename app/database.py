
from sqlalchemy import create_engine, text
from sqlalchemy.engine import URL
from sqlalchemy.orm import sessionmaker, DeclarativeBase

from app.config import (
    DB_HOST,
    DB_PORT,
    DB_NAME,
    DB_USER,
    DB_PASSWORD,
    validate_database_config
)


#========================
#Database Configuration
#========================

#Validate database settings before configuring the engine
validate_database_config()

#Construct the connection URL without manually encoding
#special characters in the database password
DATABASE_URL = URL.create(
    drivername="mysql+pymysql",
    username=DB_USER,
    password=DB_PASSWORD,
    host=DB_HOST,
    port=int(DB_PORT),
    database=DB_NAME,
    query={"charset": "utf8mb4"}
)


#========================
#Database Engine
#========================

#Create an engine that manages database connections
#and reuses them through a connection pool
engine = create_engine(
    DATABASE_URL,
    pool_pre_ping=True,
    pool_recycle=1800,
    pool_size=5,
    max_overflow=10,
    echo=False
)


#========================
#Session Configuration
#========================

#Create a factory that generates independent database sessions
SessionLocal = sessionmaker(
    bind=engine,
    autoflush=False,
    expire_on_commit=False
)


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
    with engine.connect() as connection:

        #Execute a lightweight query to verify connectivity
        result = connection.execute(text("SELECT 1"))

        return result.scalar_one() == 1
