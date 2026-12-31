import os
from functools import cache

from dotenv import load_dotenv
from langchain_google_genai import ChatGoogleGenerativeAI
from pydantic import BaseModel
from tavily import TavilyClient

load_dotenv()

GLOBAL_TIMEOUT = 180
API_TIMEOUT = 30
MAX_ATTEMPTS = 3


def setting(name: str, default: int, maximum: int = 86400) -> int:
    """Read a positive integer without echoing invalid environment values."""
    key = f"RESEARCHPILOT_{name}"
    try:
        value = int(os.getenv(key, str(default)))
    except ValueError:
        value = 0
    if not 1 <= value <= maximum:
        raise ValueError(f"{key} must be an integer between 1 and {maximum}.")
    return value


def _preserve_rate_limit(response, **kwargs):
    # The SDK otherwise discards the Retry-After header on every 429.
    if response.status_code == 429 and response.headers.get("Retry-After"):
        response.raise_for_status()


@cache
def get_tavily_client() -> TavilyClient:
    """Create and return a TavilyClient instance using the API key from environment variables."""
    api_key = os.getenv("TAVILY_API_KEY", "").strip()
    if not api_key:
        raise ValueError("TAVILY_API_KEY is not set in the environment variables.")
    client = TavilyClient(api_key=api_key)
    client.session.hooks["response"].append(_preserve_rate_limit)
    return client


def get_gemini_api_key() -> str:
    """Retrieve the Gemini API key from environment variables."""
    api_key = os.getenv("GEMINI_API_KEY", "").strip()
    if not api_key:
        raise ValueError("GEMINI_API_KEY is not set in the environment variables.")
    return api_key


CHARACTER_LIMIT = 1500
PAGE_CONTENT_LIMIT = 6000


@cache
def get_model() -> ChatGoogleGenerativeAI:
    """Create the shared model only when an agent needs it."""
    return ChatGoogleGenerativeAI(
        model=os.getenv("GEMINI_MODEL", "").strip() or "gemini-3.5-flash-lite",
        api_key=get_gemini_api_key(),
        # This SDK maps retries to the total number of HTTP attempts.
        retries=1,
    )


def get_structured_model(schema: type[BaseModel]):
    """Bind each agent's response schema to the configured model."""
    return get_model().with_structured_output(schema)
