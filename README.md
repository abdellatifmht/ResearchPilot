# ResearchPilot

ResearchPilot turns a question into a Markdown report with numbered citations.
It uses LangGraph to coordinate web research through Tavily and structured
analysis, writing and factual review through Gemini.

See the [changelog in French](CHANGELOG.md) for features, fixes and migration notes.

## Quick start

Install [uv](https://docs.astral.sh/uv/) and run these commands from the project root.

```sh
uv python install 3.14
uv sync --locked
uv run --locked researchpilot --help
```

## Local web interface

Run `uv run --locked researchpilot-web` and open [ResearchPilot](http://127.0.0.1:8765)
in your browser. Use `--port 8766` if the default port is busy. Stop the server
with Ctrl+C.

![ResearchPilot web interface in French](docs/interface.png)

The French interface lets you pick a report language, follow the agents,
review citations and validation issues, and download Markdown. Open
**Rapport d’exemple** to explore the interface without API keys.

The verification summary stays in French. The validator writes its detailed
feedback in the report language. Older history entries show a French summary
based on their saved verdict without sending the report back to Gemini.

The server listens on the loopback interface and runs one search at a time.
Keep it on a trusted personal machine. Live queries use your Gemini and Tavily
accounts. The browser keeps the ten most recent reports in session storage
for the current tab. Download a report to keep it. Web requests do not write
to the CLI report directory.

## Live research and CLI

For live research, copy `.env.example` to `.env` and set `GEMINI_API_KEY`
and `TAVILY_API_KEY`, or export both variables in your shell. Set
`GEMINI_MODEL` to override the default model. Choose a Gemini model that
supports tool calls and structured output. Keep the keys out of Git.

If you used an older installation and see an import error for `load_dotenv`,
run `uv sync --locked --reinstall-package python-dotenv` once.

```sh
uv run --locked researchpilot "How do city trees affect summer temperatures?"
uv run --locked researchpilot --language fr --output-dir reports/trees "Îlots de chaleur et arbres urbains"
uv run --locked researchpilot --no-export "What is urban forestry?"
```

Omit the question for an interactive prompt. The report language defaults to
the language detected by the researcher. The default destination is
`reports/research_report.md`. A later run in the same directory replaces this
file. Use a separate directory for each report you want to keep.

## Local research memory

The Memory Manager is enabled by default. It stores the question, validated
Markdown report, cited titles and URLs, language and timestamp in a local
ChromaDB collection. A new validated answer to the same question in the same
language replaces the previous one. Reports flagged for review are skipped.

ChromaDB embeds questions locally with MiniLM. The first embedding requires
a one-time model download of about 79 MiB. No Chroma server or additional
API key is needed. From the same working directory, try the following commands.

```sh
uv run --locked researchpilot --language fr "Arbres et chaleur en ville"
uv run --locked researchpilot --recall "Chaleur en ville et arbres"
uv run --locked researchpilot --no-memory --no-export "Urban forestry"
```

- `--recall` prints up to three saved reports with their dates. It works
  without Gemini or Tavily keys. Use `--language fr` to filter by report language.
- Normal searches still collect fresh sources. Up to three additional URLs
  from related reports can enter the twenty-page analysis budget. They go
  through extraction, grounding and factual review again. The saved report
  text is never passed to the agents as evidence.
- Uncheck **Mémoire locale** in the web form or use `--no-memory` to skip both
  reading and writing. In Python use `run_research_pilot(query, use_memory=False)`.
  The result includes `memory.status`, `memory.matched_reports` and
  `memory.added_sources`. The Verification tab displays the same information.
- The default database lives under `.researchpilot/chroma/` in the current
  working directory and is ignored by Git. Set `RESEARCHPILOT_MEMORY_DIR`
  to a private absolute path to share it across working directories.
  The database persists after browser history is cleared and is shared by
  users with access to that directory. The `--no-export` flag only disables
  the standalone Markdown file.

See the [French memory guide](docs/MEMOIRE.md) for matching criteria and storage details.

## Time limits and retries

Each research run uses a dedicated worker. The web interface, CLI and
`run_research_pilot()` share the following settings. Set them in the environment
or in `.env` and restart the local web server to apply changes.

| Variable | Default | Meaning |
| --- | --- | --- |
| `RESEARCHPILOT_GLOBAL_TIMEOUT` | 180 | Seconds for the whole agent workflow, including worker startup and retry waits |
| `RESEARCHPILOT_API_TIMEOUT` | 30 | Timeout in seconds passed to each provider, capped by the remaining time |
| `RESEARCHPILOT_MAX_ATTEMPTS` | 3 | Total attempts per provider call including the first one |

Use whole seconds from 1 to 86400 and 1 to 10 attempts. Set attempts to 1
to disable retries. Temporary errors trigger delays of 2 and 4 seconds
by default. A longer provider delay takes precedence. If there is too
little time to wait, the workflow stops immediately. The parent writes
Markdown only after the worker returns successfully.

## Reading the result

1. The researcher ranks web results and keeps up to 20 distinct sources.
2. The analyst extracts facts, supporting passages and contradictions from
   readable pages. [Grounding](src/researchpilot/tools/grounding.py) matches
   each excerpt against the text extracted from its cited pages. Only matching
   references and facts go to the writer. If none match, the run stops before
   drafting or exporting a report.
3. The writer drafts sections with source identifiers. The validator checks
   paragraph support and whether the title and introduction fit the evidence.
4. The writer has one opportunity to correct citation, evidence or scope
   issues. A revised draft goes through the checks again.

The Verification tab shows how many proposed facts had matching excerpts
and how many were discarded. A text match establishes where a passage appeared.
The validator separately checks whether the passage supports the paragraph. It cannot establish
whether the underlying pages are accurate. Review the original sources before
relying on the findings. A report with incomplete or failed validation carries
a visible warning. Unknown source identifiers or URLs after correction stop
the export.

| Exit code | Meaning |
| --- | --- |
| 0 | The report passed the checks |
| 1 | A research, analysis or writing step failed |
| 2 | Missing credentials or invalid command arguments |
| 3 | A report was produced and needs review |
| 130 | Input was interrupted |

## Python API

```python
from researchpilot import run_research_pilot

result = run_research_pilot("Urban trees and heat", language="fr", output_format=None)
print(result["report"])
print(result["report_validated"])
print(result["validation"]["grounding"])
print(result["memory"])
print(result["validation"]["factual"]["unsupported_claims"])
```

## Code organization

Under `src/researchpilot/`, the agents decide when to call a model or a tool.
The tools handle provider requests and data processing.

- [agents/graph.py](src/researchpilot/agents/graph.py) runs research, analysis
  and writing in order. The researcher runs its own tool loop. The writer
  requests factual review and can revise the draft once.
- [agents/memory.py](src/researchpilot/agents/memory.py) handles recall before
  research and saving after validation. [tools/memory.py](src/researchpilot/tools/memory.py)
  handles vector search, persistence and source deduplication.
- [tools/research.py](src/researchpilot/tools/research.py) registers the four
  Tavily tools. [tools/analysis.py](src/researchpilot/tools/analysis.py) prepares
  pages for analysis and checks source identifiers.
- [tools/citations.py](src/researchpilot/tools/citations.py) resolves references,
  [tools/validation.py](src/researchpilot/tools/validation.py) prepares claims
  and combines assessments, and [tools/write.py](src/researchpilot/tools/write.py)
  renders and exports Markdown.
- [schemas.py](src/researchpilot/schemas.py) defines the shared Pydantic models.

For direct graph imports, replace `researchpilot.graph` with
`researchpilot.agents.graph`. The public Python import above is unchanged.

## Development

The tests use simulated provider responses and require no API keys.
Run `make check` or use the individual commands below.

```sh
uv run --locked ruff format --check .
uv run --locked ruff check .
uv run --locked pyright
uv run --locked python -m unittest discover -s tests/unit -v
uv build
```

## License

MIT
