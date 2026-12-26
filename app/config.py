import os
from pathlib import Path

from dotenv import load_dotenv


#========================
#Environment Configuration
#========================

#Determine the project root regardless of the working directory
PROJECT_ROOT = Path(__file__).resolve().parent.parent

#Locate the .env file
ENV_FILE = PROJECT_ROOT / ".env"

#Load environment variables
if os.getenv("PANTRY_CHEF_CLOUD_DEMO") != "1":
    load_dotenv(dotenv_path=ENV_FILE)


#========================
#Gemini Configuration
#========================

GEMINI_API_KEY = os.getenv("GEMINI_API_KEY")

GEMINI_MODEL = os.getenv(
    "GEMINI_MODEL",
    "gemini-3.8-flash"
)


#========================
#MySQL Configuration
#========================

#Default to a locally hosted MySQL server
DB_HOST = os.getenv("DB_HOST", "localhost")
DB_PORT = os.getenv("DB_PORT", "3306")
DB_NAME = os.getenv("DB_NAME", "pantry_chef")

#Retrieve database credentials without hardcoding them
DB_USER = os.getenv("DB_USER")
DB_PASSWORD = os.getenv("DB_PASSWORD")


#========================
#Configuration Validation
#========================

def validate_config() -> None:
    """
    Validate the configuration required for Gemini operations.
    """

    if not GEMINI_API_KEY or not GEMINI_API_KEY.strip():
        raise ValueError(
            "GEMINI_API_KEY is missing. "
            "Please configure it in your .env file."
        )

    if not GEMINI_MODEL or not GEMINI_MODEL.strip():
        raise ValueError(
            "GEMINI_MODEL is missing."
        )


def validate_database_config() -> None:
    """
    Validate the configuration required to connect to MySQL.

    This validates configuration values without establishing an actual database connection.
    """

    required_settings = {
        "DB_HOST": DB_HOST,
        "DB_PORT": DB_PORT,
        "DB_NAME": DB_NAME,
        "DB_USER": DB_USER,
        "DB_PASSWORD": DB_PASSWORD
    }

    #Identify all missing or empty configuration values
    missing_settings = [
        name
        for name, value in required_settings.items()
        if not value or not value.strip()
    ]

    #Report missing settings without exposing credentials
    if missing_settings:
        raise ValueError(
            "Missing database configuration: "
            + ", ".join(missing_settings)
            + ". Please check your .env file."
        )

    #Convert the port from a string to an integer
    try:
        port = int(DB_PORT)

    except ValueError as error:
        raise ValueError(
            "DB_PORT must be an integer."
        ) from error

    #Ensure the port is within the valid TCP port range
    if not 1 <= port <= 65535:
        raise ValueError(
            "DB_PORT must be between 1 and 65535."
        )
