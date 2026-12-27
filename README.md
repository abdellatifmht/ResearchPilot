# ResearchPilot

ResearchPilot turns a question into a Markdown report with numbered citations.
It uses LangGraph to coordinate web research through Tavily and structured
analysis, writing and factual review through Gemini.

## Quick start

Install [uv](https://docs.astral.sh/uv/) and run these commands from the project root.

```sh
uv python install 3.14
uv sync --locked
uv run --locked researchpilot --help
```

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

## Reading the result

1. The researcher ranks web results and keeps up to 20 distinct sources.
2. The analyst extracts facts, supporting passages and contradictions from
   readable pages. Each source keeps a stable identifier.
3. The writer drafts sections with source identifiers. The validator checks
   paragraph support and whether the title and introduction fit the evidence.
4. The writer has one opportunity to correct citation, evidence or scope
   issues. A revised draft goes through the checks again.

The validator compares paragraphs with extracted evidence. It cannot establish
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
print(result["validation"]["factual"]["unsupported_claims"])
```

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
