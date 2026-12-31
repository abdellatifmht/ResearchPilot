# ResearchPilot - Errors Found and Fixes Applied

## Issues Encountered

### 1) CLI / Graph integration crash (`ValueError: At least one source with a valid URL is required.`)
- **Where:** `src/researchpilot/cli.py`, `src/researchpilot/agents/graph.py`, `src/researchpilot/agents/analyst.py`
- **Symptom:** Running `uv run researchpilot` with a query (e.g. "qui est messi") failed in the `analyst` node when calling `analysis_agent(sources)`. The analyst requires at least one valid source URL; the graph was passing empty/invalid sources.
- **Root cause:** 
  - The graph was reworked to run researcher then analyst, but `research_agent` returned sources inconsistently (tool message content formats changed/weren't parsed correctly).
  - `researcher` sometimes collected no sources from `ToolMessage` objects (content serialized as strings).
  - `graph.py` didn't guard against missing/empty sources and would still call the analyst, causing a hard failure.
  - `cli.py` assumed `result["research_output"]`, `result["sources"]`, `result["analysis_report"]` always existed and had specific shapes.

### 2) Researcher not returning sources / filtering too aggressively
- **Where:** `src/researchpilot/agents/researcher.py`
- **Symptom:** `research_agent("qui est messi")` returned `sources: []` even though Tavily returned results. The analyst never got URLs to fetch/analyze.
- **Root causes:**
  - `_source_records()` only looked for certain keys and didn't robustly parse `ToolMessage.content` when it was a JSON string (common with LangGraph/LangChain serialization). Also failed on Python reprs in some cases.
  - The graph's researcher node collected sources only from `ToolMessage` with `name == "web_search"` in the old version; in practice the tool results came through differently / were stringified.
  - After the agent graph refactor, source extraction needed to be more defensive.

### 3) Orphaned/duplicate tooling directories
- **Where:** `src/researchpilot/tools/analyse/` vs `src/researchpilot/tools/analysis/`
- **Symptom:** During rebase/merge there was a conflict (`CONFLICT (modify/delete): src/researchpilot/tools/analyse/__init__.py deleted in HEAD and modified in incoming`). At that time the codebase used `tools.analysis.SourceContentTools` (imported by `analyst.py`), while `tools.analyse` appeared to be a stray/duplicate.
- **Fix:** Removed the `analyse` directory to avoid confusion and keep a single source of truth for analysis tools.

## Current behavior

- `agents/researcher.py` collects source records from tool messages. If
  ranking yields no usable sources, it requests a fallback search.
- `tools/research.py` handles serialized records, query variations and
  source ranking. Both the researcher and the analyst use the same
  extraction method.
- `tools/analysis.py` prepares readable pages and validates the analyst’s
  references. This replaces the earlier duplicate analysis packages.
- `agents/graph.py` stops on missing sources or unsuccessful stages.
  `cli.py` reports the failure and returns a nonzero exit code.

See [the troubleshooting notes](PROBLEMS_AND_FIXES.md) for the failure
cases and [the README](../README.md) for commands and exit codes.
