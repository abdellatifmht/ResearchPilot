import ast
import json
from datetime import UTC, datetime
from typing import Any
from urllib.parse import urlparse

from langchain_core.tools import tool
from tavily.errors import TimeoutError as TavilyTimeout

from researchpilot.languages import SUPPORTED_LANGUAGES
from researchpilot.tools.citations import is_source_url, normalize_url
from researchpilot.utils import CHARACTER_LIMIT, PAGE_CONTENT_LIMIT, get_tavily_client
from researchpilot.utils.resilience import call_api, failure_kind

__all__ = [
    "TavilySearchTools",
    "filter_sources",
    "parse_summary",
    "research_tools",
    "source_records",
    "tavily_tools",
]


TRUSTED_DOMAIN_SUFFIXES = (".gov", ".edu", ".int")
TRUSTED_DOMAINS = {
    "bbc.com",
    "reuters.com",
    "who.int",
    "un.org",
    "worldbank.org",
}
MIN_RELEVANCE_SCORE = 0.35


def _search_queries(query: str) -> list[str]:
    """Create complementary queries instead of relying on one search wording."""
    return [
        query,
        f"{query} official primary source",
        f"{query} latest evidence report",
    ]


def _reliability_score(url: str) -> float:
    """Estimate source reliability from domain signals available in a result."""
    parsed = urlparse(url)
    hostname = (parsed.hostname or "").lower().removeprefix("www.")

    if hostname in TRUSTED_DOMAINS or hostname.endswith(TRUSTED_DOMAIN_SUFFIXES):
        return 1.0
    if parsed.scheme == "https":
        return 0.6
    return 0.4


def _freshness_score(published_date: Any) -> float:
    """Return a comparable freshness score without discarding undated sources."""
    if not isinstance(published_date, str) or not published_date:
        return 0.5

    try:
        published = datetime.fromisoformat(published_date)
    except ValueError:
        return 0.5

    if published.tzinfo is None:
        published = published.replace(tzinfo=UTC)
    age_days = max((datetime.now(UTC) - published).days, 0)
    return max(0.0, 1.0 - (age_days / 3650))


def filter_sources(results: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Filter, rank, and normalize raw or already-normalized search results."""
    sources: list[dict[str, Any]] = []

    for result in results:
        if not isinstance(result, dict):
            continue
        url = result.get("url")
        title = result.get("title")
        score = result.get("score", result.get("relevance_score", 0))
        if (
            not isinstance(url, str)
            or not url.strip()
            or not isinstance(title, str)
            or not title.strip()
            or not isinstance(score, (int, float))
            or isinstance(score, bool)
            or not MIN_RELEVANCE_SCORE <= score <= 1
        ):
            continue

        url = url.strip()
        if not is_source_url(url):
            continue
        published_date = result.get("published_date")
        sources.append(
            {
                "url": url,
                "title": title,
                "excerpt": result.get("content", result.get("excerpt", "")),
                "relevance_score": score,
                "freshness_score": _freshness_score(published_date),
                "reliability_score": _reliability_score(url),
                "published_date": published_date,
            }
        )

    sources.sort(
        key=lambda source: (
            source["relevance_score"]
            * source["freshness_score"]
            * source["reliability_score"]
        ),
        reverse=True,
    )
    # Keep the strongest hit across complementary searches.
    unique: dict[str, dict[str, Any]] = {}
    for source in sources:
        unique.setdefault(normalize_url(source["url"]), source)
    return list(unique.values())


def source_records(content: Any) -> list[dict[str, Any]]:
    """Extract source records from serialized tool-message content."""
    if isinstance(content, str):
        serialized = content.strip()
        if not serialized:
            return []
        try:
            return source_records(json.loads(serialized))
        except json.JSONDecodeError, TypeError, ValueError:
            pass
        try:
            return source_records(ast.literal_eval(serialized))
        except SyntaxError, ValueError, TypeError:
            return []

    if isinstance(content, dict):
        if isinstance(content.get("url"), str):
            return [content]
        for key in ("results", "content", "text", "pages", "data"):
            if key in content:
                return source_records(content[key])
        return []

    if isinstance(content, (list, tuple)):
        records: list[dict[str, Any]] = []
        for item in content:
            records.extend(source_records(item))
        return records

    return []


def _readable_pages(
    response: dict[str, Any], limit: int = PAGE_CONTENT_LIMIT
) -> list[dict[str, str]]:
    pages = []
    for page in response.get("results") or []:
        if not isinstance(page, dict):
            continue
        url, content = page.get("url"), page.get("raw_content")
        if (
            isinstance(url, str)
            and url.strip()
            and isinstance(content, str)
            and content.strip()
        ):
            pages.append({"url": url.strip(), "raw_content": content[:limit]})
    return pages


class ResearchError(RuntimeError):
    """Raised when a topic cannot be researched."""


def additional_sources(
    queries: list[str], sources: list[dict[str, Any]]
) -> list[dict[str, Any]]:
    """Keep up to two new URLs per gap within the overall twenty-page budget."""
    seen = {normalize_url(item["url"]) for item in sources}
    extra = []
    for query in queries:
        if len(seen) >= 20:
            break
        results = filter_sources(tavily_tools.web_search(query))
        added = 0
        for item in results:
            key = normalize_url(item["url"])
            if key not in seen:
                seen.add(key)
                extra.append(item)
                added += 1
            if added == 2 or len(seen) >= 20:
                break
    return extra


class TavilySearchTools:
    """A class to perform searches using the Tavily API."""

    @staticmethod
    def _compact_results(results: list[dict[str, Any]]) -> list[dict[str, Any]]:
        """Compact the search results to only include relevant information.

        Args:
            results (list[dict]): The search results.

        Returns:
            list[dict]: A list of compacted search results.
        """
        compacted = []

        for result in results:
            if not isinstance(result, dict):
                continue
            item = {
                key: result.get(key)
                for key in (
                    "title",
                    "url",
                    "score",
                    "content",
                    "published_date",
                )
                if key in result
            }

            # Avoid sending excessively long content to the LLM.
            content = item.get("content")
            if isinstance(content, str):
                item["content"] = content[:CHARACTER_LIMIT]

            compacted.append(item)

        return compacted

    def web_search(self, query: str, max_results: int = 5) -> list[dict[str, Any]]:
        """Perform a web search using the Tavily API."""
        try:
            search_results = call_api(
                get_tavily_client().search, query, max_results=max_results
            )
            return self._compact_results(search_results.get("results") or [])

        except (OSError, TavilyTimeout) as e:
            if failure_kind(e) in {"rate", "quota", "auth"}:
                raise
            raise ResearchError("Error during web search.") from e

    def search(self, query: str, max_results: int = 5) -> list[dict[str, Any]]:
        """Search the web for relevant information. Return at most 1 to 20 ranked results."""
        if not query.strip():
            raise ValueError("Search query cannot be empty.")
        if not 1 <= max_results <= 20:
            raise ValueError("max_results must be between 1 and 20.")
        raw_results: list[dict[str, Any]] = []
        last_error = None
        for optimized_query in _search_queries(query.strip()):
            try:
                raw_results.extend(self.web_search(optimized_query, max_results))
            except ResearchError as exc:
                last_error = exc
        ranked = filter_sources(raw_results)
        if not ranked and last_error:
            raise last_error
        return ranked[:max_results]

    def extract_page_content(self, urls: list[str]) -> dict[str, Any]:
        """Extract readable content from the first 20 distinct web URLs."""
        return self.read_pages(urls, PAGE_CONTENT_LIMIT)

    def read_pages(self, urls: list[str], limit: int) -> dict[str, Any]:
        """Apply the analyst's page budget outside the model-callable tool."""
        valid_urls = list(dict.fromkeys(url.strip() for url in urls if url.strip()))
        if not valid_urls:
            raise ValueError("At least one non-empty URL is required.")
        try:
            page_contents = call_api(get_tavily_client().extract, valid_urls[:20])

            return {
                "results": _readable_pages(page_contents, limit),
                "failed_results": page_contents.get("failed_results", []),
            }

        except (OSError, TavilyTimeout) as e:
            raise ResearchError("Error during page content extraction.") from e

    def map_website(self, url: str) -> list[dict]:
        """Discover pages and links available on a website."""
        if not url.strip():
            raise ValueError("Website URL cannot be empty.")
        try:
            mapped_websites = call_api(get_tavily_client().map, url.strip())
            return mapped_websites.get("results", [])

        except (OSError, TavilyTimeout) as e:
            raise ResearchError("Error during website mapping.") from e

    def crawl_website(self, url: str, max_depth: int = 2) -> list[dict]:
        """Crawl a website and return page content. Use a depth between 1 and 5."""
        if not url.strip():
            raise ValueError("Website URL cannot be empty.")
        if not 1 <= max_depth <= 5:
            raise ValueError("max_depth must be between 1 and 5.")
        try:
            crawled_websites = call_api(
                get_tavily_client().crawl, url.strip(), max_depth
            )
            return _readable_pages(crawled_websites)
        except (OSError, TavilyTimeout) as e:
            raise ResearchError("Error during website crawling.") from e


# Bind the same methods for direct use and for LangGraph tool calling.
tavily_tools = TavilySearchTools()
research_tools = [
    tool("web_search")(tavily_tools.search),
    tool(tavily_tools.extract_page_content),
    tool(tavily_tools.map_website),
    tool(tavily_tools.crawl_website),
]


def parse_summary(content: Any) -> tuple[str, str]:
    """Read JSON, fenced JSON, or a plain-text response from the researcher."""
    if isinstance(content, list):
        content = "\n".join(
            block if isinstance(block, str) else block["text"]
            for block in content
            if isinstance(block, str)
            or (
                isinstance(block, dict)
                and block.get("type") == "text"
                and isinstance(block.get("text"), str)
            )
        )
    text = str(content or "").strip()
    fallback = "The search did not produce any usable response."
    cleaned = text
    if text.startswith("```"):
        cleaned = "\n".join(text.splitlines()[1:]).removesuffix("```").strip()
    try:
        data = json.loads(cleaned)
    except ValueError:
        return "", text or fallback
    if not isinstance(data, dict):
        return "", text or fallback
    code = str(data.get("language") or "").strip().lower()
    return (
        code if code in SUPPORTED_LANGUAGES else "",
        str(data.get("summary") or "").strip() or fallback,
    )
