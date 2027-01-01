import argparse
import os
import sys
from typing import Any

from .agents.graph import run_research_pilot
from .depth import PROFILES
from .languages import SUPPORTED_LANGUAGES
from .tools.memory import search_reports
from .utils.resilience import DeadlineExceeded


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Research a question and write a cited Markdown report."
    )
    parser.add_argument(
        "query", nargs="?", help="Research question (interactive if omitted)"
    )
    parser.add_argument(
        "--language",
        choices=sorted(SUPPORTED_LANGUAGES),
        help="Report language (default: auto-detect)",
    )
    parser.add_argument(
        "--depth",
        choices=tuple(PROFILES),
        default="standard",
        help="Report depth (default: standard). Word targets depend on available evidence.",
    )
    parser.add_argument(
        "--output-dir", default="reports", help="Directory for research_report.md"
    )
    parser.add_argument(
        "--no-export",
        action="store_true",
        help="Print the report without writing a file",
    )
    memory_options = parser.add_mutually_exclusive_group()
    memory_options.add_argument(
        "--no-memory",
        action="store_true",
        help="Skip reading and saving local research memory",
    )
    memory_options.add_argument(
        "--recall",
        action="store_true",
        help="Show related saved reports without running a new search",
    )
    args = parser.parse_args(argv)
    if args.recall:
        if not args.query or not args.query.strip():
            parser.error("--recall requires a question")
        try:
            matches = search_reports(args.query, args.language)
        except Exception:  # noqa: BLE001 - keep database errors private
            print("Local research memory is unavailable.", file=sys.stderr)
            return 1
        if not matches:
            print("No related reports in local memory.")
        for match in matches:
            print(
                f"Saved {match['saved_at']} | {match['question']}\n{match['report']}\n"
            )
        return 0
    missing = [
        name
        for name in ("GEMINI_API_KEY", "TAVILY_API_KEY")
        if not os.getenv(name, "").strip()
    ]
    if missing:
        print(f"Set {', '.join(missing)} in .env or the environment.", file=sys.stderr)
        return 2

    try:
        query = (
            args.query
            if args.query is not None
            else input("Enter your research query: ")
        )
        result = run_research_pilot(
            query,
            language=args.language,
            output_format=None if args.no_export else "markdown",
            output_dir=args.output_dir,
            use_memory=not args.no_memory,
            depth=args.depth,
        )
    except EOFError, KeyboardInterrupt:
        return 130
    except DeadlineExceeded:
        print(
            "ResearchPilot: global time limit exceeded or insufficient for another attempt.",
            file=sys.stderr,
        )
        return 1
    except (ValueError, RuntimeError) as exc:
        print(f"ResearchPilot: {exc}", file=sys.stderr)
        return 1

    _print_result(result)
    if args.no_export:
        print(result["report"])
    return 0 if result["report_validated"] else 3


def _print_result(result: dict[str, Any]) -> None:
    if memory := result.get("memory"):
        print(
            f"Memory: {memory['status']} | {memory.get('matched_reports', 0)} related reports | {memory['added_sources']} prior sources submitted for extraction"
        )
    print("Research Agent Result:")
    print(result.get("research_output", ""))
    print("\nSources:")
    for source in result.get("sources") or []:
        if isinstance(source, dict):
            print(f"- {source.get('url', '')}")
    print("\nAnalysis Report:")

    analysis_report = result.get("analysis_report") or {}
    summaries = analysis_report.get("source_summaries", [])

    if summaries:
        print("\nSource Summaries:")
        for summary in summaries[:5]:
            if isinstance(summary, dict):
                source_id = summary.get("source_id", "")
                prefix = f"[{source_id}] " if source_id else ""
                print(
                    f"- {prefix}{summary.get('source_url', '')}: "
                    f"{summary.get('summary', '')}"
                )
    else:
        print("No source summaries available.")

    if grounding := analysis_report.get("grounding"):
        print(
            f"\nSource matching: {grounding['kept_facts']} facts with matching excerpts, "
            f"{grounding['discarded_facts']} discarded, "
            f"{grounding['removed_attributions']} extra source references removed."
        )
    atomic_facts = analysis_report.get("atomic_facts", [])
    if atomic_facts:
        print("\nAtomic Facts:")
        for fact in atomic_facts[:5]:
            if isinstance(fact, dict):
                print(f"- {fact.get('statement', '')}")
                print(f"  Category: {fact.get('category', '')}")
                print(f"  Source IDs: {', '.join(fact.get('source_ids', []))}")
                print(f"  Confidence: {fact.get('confidence', 'medium')}")
    else:
        print("No atomic facts available.")

    contradictions = analysis_report.get("contradictions", [])
    if contradictions:
        print("\nContradictions:")
        for contradiction in contradictions[:5]:
            if isinstance(contradiction, dict):
                print(f"- {contradiction.get('claim', '')}")
    else:
        print("\nNo contradictions available.")

    validation = result.get("validation") or {}
    if coverage := validation.get("coverage"):
        print(f"\nDepth: {result['depth']} | Follow-up: {coverage['followup']}")
        for topic in coverage["topics"]:
            status = {True: "covered", False: "not covered", None: "not assessed"}[
                topic["covered"]
            ]
            print(f"- {topic['heading']} ({topic['facts']} facts, {status})")
    status = "passed" if result.get("report_validated") else "not passed"
    print(f"\nValidation: {status}")
    factual = validation.get("factual") or {}
    if not result.get("report_validated"):
        if (validation.get("citations") or {}).get("valid") is False:
            print("Some citations do not match the bibliography.")
        if (validation.get("structure") or {}).get("valid") is False:
            print("Required report sections are missing.")
        if factual.get("valid") is not True:
            print(factual.get("message") or "Review the report.")
        if factual.get("scope_alignment") is False:
            print(
                factual.get("scope_comment") or "The scope does not match the report."
            )
        elif factual.get("scope_alignment") is None:
            print("The scope check could not be completed.")
    unsupported = factual.get("unsupported_claims", [])
    if unsupported:
        print(f"Unsupported claims: {len(unsupported)}")

    path = result.get("export_path")
    if path:
        print(f"\nReport exported to: {path}")


if __name__ == "__main__":
    raise SystemExit(main())
