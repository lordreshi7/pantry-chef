from collections.abc import Iterator

import pytest
from sqlalchemy import BigInteger, Integer, MetaData, create_engine, event
from sqlalchemy.orm import Session, sessionmaker

from app import models


#========================
#Isolated SQLite fixture
#========================

@pytest.fixture
def sessions() -> Iterator[sessionmaker[Session]]:
    engine = create_engine("sqlite://")

    @event.listens_for(engine, "connect")
    def configure(connection, _):
        connection.execute("PRAGMA foreign_keys=ON")
        connection.create_collation("utf8mb4_bin", lambda a, b: (a > b) - (a < b))

    #SQLite allocates row IDs only for INTEGER. Adapt a copy of the metadata.
    metadata = MetaData()
    for table in models.Base.metadata.sorted_tables:
        copy = table.to_metadata(metadata)
        for column in copy.columns:
            if isinstance(column.type, BigInteger):
                column.type = Integer()
    metadata.create_all(engine)
    try:
        yield sessionmaker(engine, autoflush=False)
    finally:
        engine.dispose()
