
import os
from pathlib import Path

from dotenv import load_dotenv


#Determine the project root
PROJECT_ROOT = Path(__file__).resolve().parent.parent

#Locate the .env file
ENV_FILE = PROJECT_ROOT / ".env"

#Load environment variables
load_dotenv(dotenv_path=ENV_FILE)

#Gemini configuration
GEMINI_API_KEY = os.getenv("GEMINI_API_KEY")
GEMINI_MODEL = os.getenv(
    "GEMINI_MODEL",
    "gemini-3.8-flash"
)


def validate_config() -> None:
    """
    Validate the required application configuration.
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
