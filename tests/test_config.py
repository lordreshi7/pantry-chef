
import pytest

from app import config


#========================
#Test Configuration
#========================

@pytest.fixture
def valid_database_config(monkeypatch):
    """
    Provide valid database settings without depending on
    the actual credentials stored in the .env file.
    """

    monkeypatch.setattr(config, "DB_HOST", "localhost")
    monkeypatch.setattr(config, "DB_PORT", "3306")
    monkeypatch.setattr(config, "DB_NAME", "pantry_chef")
    monkeypatch.setattr(config, "DB_USER", "test_user")
    monkeypatch.setattr(config, "DB_PASSWORD", "test_password")


#========================
#Configuration Tests
#========================

def test_valid_database_config(valid_database_config):
    #Validation should complete without raising an exception
    config.validate_database_config()


@pytest.mark.parametrize(
    "setting",
    [
        "DB_HOST",
        "DB_PORT",
        "DB_NAME",
        "DB_USER",
        "DB_PASSWORD"
    ]
)
def test_missing_database_setting(
    valid_database_config,
    monkeypatch,
    setting
):
    #Remove one required setting at a time
    monkeypatch.setattr(config, setting, None)

    #Verify that validation identifies the missing setting
    with pytest.raises(ValueError, match=setting):
        config.validate_database_config()


def test_empty_database_password(
    valid_database_config,
    monkeypatch
):
    #A password containing only whitespace should be rejected
    monkeypatch.setattr(config, "DB_PASSWORD", "   ")

    with pytest.raises(ValueError, match="DB_PASSWORD"):
        config.validate_database_config()


def test_non_numeric_database_port(
    valid_database_config,
    monkeypatch
):
    #Simulate an incorrectly configured port
    monkeypatch.setattr(config, "DB_PORT", "invalid")

    with pytest.raises(
        ValueError,
        match="DB_PORT must be an integer"
    ):
        config.validate_database_config()


@pytest.mark.parametrize(
    "port",
    ["0", "-1", "65536"]
)
def test_database_port_out_of_range(
    valid_database_config,
    monkeypatch,
    port
):
    #Verify that ports outside the valid TCP range are rejected
    monkeypatch.setattr(config, "DB_PORT", port)

    with pytest.raises(
        ValueError,
        match="DB_PORT must be between 1 and 65535"
    ):
        config.validate_database_config()
