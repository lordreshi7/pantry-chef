import os

import pytest
from unittest.mock import MagicMock, patch

from sqlalchemy.exc import OperationalError


#========================
#Test Configuration
#========================

@pytest.fixture
def database_module():
    """Keep mocked engines and session factories local to each test."""
    from app import database

    database.get_session_factory.cache_clear()
    database.get_engine.cache_clear()
    try:
        yield database
    finally:
        database.get_session_factory.cache_clear()
        database.get_engine.cache_clear()


def test_lazy_database_setup(database_module, monkeypatch: pytest.MonkeyPatch) -> None:
    from app import config

    monkeypatch.setattr(config, "DB_USER", None)
    with patch.object(database_module, "create_engine") as create:
        with pytest.raises(ValueError, match="DB_USER"):
            database_module.get_engine()
        create.assert_not_called()

        monkeypatch.setattr(config, "DB_USER", "test_user")
        monkeypatch.setattr(config, "DB_PASSWORD", "test_password")
        monkeypatch.setattr(config, "DB_HOST", "localhost")
        monkeypatch.setattr(config, "DB_PORT", "3306")
        monkeypatch.setattr(config, "DB_NAME", "pantry_chef")
        assert database_module.engine is database_module.get_engine()
        assert database_module.SessionLocal.kw["bind"] is create.return_value
        create.assert_called_once()
        assert create.call_args.args[0].username == "test_user"


#========================
#Database Unit Tests
#========================

def test_successful_database_connection(database_module):
    #Simulate a successful response from MySQL
    with patch.object(database_module, "get_engine") as get_engine:
        mock_engine = get_engine.return_value

        mock_connection = MagicMock()

        mock_engine.connect.return_value.__enter__.return_value = (
            mock_connection
        )

        mock_connection.execute.return_value.scalar_one.return_value = 1

        assert database_module.check_connection() is True

        mock_engine.connect.assert_called_once()
        mock_connection.execute.assert_called_once()

        #Verify that the expected SQL query was executed
        query = mock_connection.execute.call_args.args[0]

        assert str(query) == "SELECT 1"


def test_unexpected_database_response(database_module):
    #Simulate an unexpected response from the connectivity query
    with patch.object(database_module, "get_engine") as get_engine:
        mock_engine = get_engine.return_value

        mock_connection = MagicMock()

        mock_engine.connect.return_value.__enter__.return_value = (
            mock_connection
        )

        mock_connection.execute.return_value.scalar_one.return_value = 0

        assert database_module.check_connection() is False


def test_database_connection_failure(database_module):
    #Simulate a database server that cannot be reached
    with patch.object(database_module, "get_engine") as get_engine:
        mock_engine = get_engine.return_value

        mock_engine.connect.side_effect = OperationalError(
            statement=None,
            params=None,
            orig=Exception("Connection refused")
        )

        #Verify that connection errors are propagated to the caller
        with pytest.raises(OperationalError):
            database_module.check_connection()


def test_database_connection_released(database_module):
    #Verify that the connection context manager is properly exited
    with patch.object(database_module, "get_engine") as get_engine:
        mock_engine = get_engine.return_value

        mock_context = mock_engine.connect.return_value
        mock_connection = mock_context.__enter__.return_value

        mock_connection.execute.return_value.scalar_one.return_value = 1

        database_module.check_connection()

        mock_context.__exit__.assert_called_once_with(
            None,
            None,
            None
        )


#========================
#Database Integration Tests
#========================

@pytest.mark.integration
@pytest.mark.skipif(
    os.getenv("RUN_DB_INTEGRATION") != "1",
    reason="Database integration tests are disabled."
)
def test_live_database_connection():
    """
    Verify connectivity using the actual MySQL server
    and application credentials.
    """

    from sqlalchemy import create_engine, text
    from sqlalchemy.engine import URL
    from app import config

    config.validate_database_config()

    database_url = URL.create(
        drivername="mysql+pymysql",
        username=config.DB_USER,
        password=config.DB_PASSWORD,
        host=config.DB_HOST,
        port=int(config.DB_PORT),
        database=config.DB_NAME
    )

    #Use a separate engine with the actual database credentials
    live_engine = create_engine(
        database_url,
        pool_pre_ping=True
    )

    try:
        with live_engine.connect() as connection:

            assert connection.execute(
                text("SELECT 1")
            ).scalar_one() == 1

            assert connection.execute(
                text("SELECT DATABASE()")
            ).scalar_one() == config.DB_NAME

    finally:
        #Release all connections owned by the integration test
        live_engine.dispose()
