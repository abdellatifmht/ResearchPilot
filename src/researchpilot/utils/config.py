import os
from functools import cache

from dotenv import load_dotenv
from langchain_google_genai import ChatGoogleGenerativeAI
from pydantic import BaseModel
from tavily import TavilyClient

load_dotenv()  # Load environment variables from .env file


@cache
def get_tavily_client() -> TavilyClient:
    """Create and return a TavilyClient instance using the API key from environment variables."""
    api_key = os.getenv("TAVILY_API_KEY", "").strip()
    if not api_key:
        raise ValueError("TAVILY_API_KEY is not set in the environment variables.")
    return TavilyClient(api_key=api_key)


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
    )


def get_structured_model(schema: type[BaseModel]):
    """Bind each agent's response schema to the configured model."""
    return get_model().with_structured_output(schema)
