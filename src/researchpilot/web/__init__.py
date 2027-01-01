"""Loopback-only web interface for ResearchPilot."""

import argparse
import json
import os
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from threading import Lock
from typing import Any

from researchpilot.agents.graph import run_research_pilot
from researchpilot.agents.runner import ResearchFailure
from researchpilot.depth import PROFILES
from researchpilot.languages import SUPPORTED_LANGUAGES
from researchpilot.utils.resilience import failure_kind

ASSETS = {
    "/": ("index.html", "text/html"),
    "/app.js": ("app.js", "text/javascript"),
    "/style.css": ("style.css", "text/css"),
    "/mountains.svg": ("mountains.svg", "image/svg+xml"),
}
KEYS = ("GEMINI_API_KEY", "TAVILY_API_KEY")
busy = Lock()


def missing_keys() -> list[str]:
    return [key for key in KEYS if not os.getenv(key, "").strip()]


def report_payload(result: dict[str, Any]) -> dict[str, Any]:
    """Keep provider data and intermediate agent messages on the server."""
    validation = result["validation"]
    factual = validation["factual"]
    return {
        "query": result["query"],
        "depth": result["depth"],
        "coverage": validation.get("coverage"),
        "report": result["report"],
        "validated": result["report_validated"],
        "sources": [
            {key: source[key] for key in ("reference", "url", "title")}
            for source in result["citation_registry"]
            if source["id"] in validation["used_source_ids"]
        ],
        "language": result["language"],
        "checked": factual["checked_claims"],
        "grounding": validation.get("grounding"),
        "memory": result.get("memory"),
        "aligned": factual.get("scope_alignment"),
        "citations_ok": validation.get("citations", {}).get("valid"),
        "structure_ok": validation.get("structure", {}).get("valid"),
        "reasons": [item.get("reason", "") for item in factual["unsupported_claims"]],
        "unsupported": [item["text"] for item in factual["unsupported_claims"]],
        "scope": factual.get("scope_comment") or "",
    }


def failure_message(exc: Exception, stage: str) -> str:
    """Explain a failure without sending credentials or provider errors to the client."""
    kind = exc.kind if isinstance(exc, ResearchFailure) else failure_kind(exc)
    messages = {
        "grounding": "Aucun extrait proposé n’a pu être retrouvé dans les pages citées. Précisez votre question ou essayez d’autres sources.",
        "deadline": "Délai global dépassé ou insuffisant pour réessayer. Précisez votre question et relancez la recherche.",
        "rate": "Trop de requêtes. Réessayez dans quelques instants.",
        "quota": "Limite d’utilisation atteinte. Vérifiez vos quotas Gemini et Tavily avant de réessayer.",
        "auth": "Accès refusé. Vérifiez les clés API et leurs autorisations.",
        "network": "Service inaccessible ou délai dépassé. Vérifiez votre connexion et réessayez.",
        "temporary": "Service temporairement indisponible. Réessayez plus tard.",
    }
    if kind in messages:
        return messages[kind]
    return {
        "researcher": "La recherche n’a pas abouti. Vérifiez vos accès et précisez votre question.",
        "analyst": "L’analyse des sources a échoué. Essayez une question plus ciblée ou d’autres sources.",
        "supplement": "La recherche complémentaire a échoué. Essayez une question plus ciblée.",
        "writer": "La rédaction du rapport a échoué. Vérifiez les quotas et réessayez.",
    }.get(stage, "Recherche interrompue. Vérifiez vos accès et réessayez.")


class Handler(BaseHTTPRequestHandler):
    def _local(self) -> bool:
        port = self.connection.getsockname()[1]
        host = self.headers.get("Host")
        return (
            host in {f"127.0.0.1:{port}", f"localhost:{port}"}
            and self.headers.get("Origin", f"http://{host}") == f"http://{host}"
        )

    def _headers(self, mime: str, status: int = 200) -> None:
        self.send_response(status)
        self.send_header("Content-Type", f"{mime}; charset=utf-8")
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header(
            "Content-Security-Policy",
            "default-src 'self'; frame-ancestors 'none'; base-uri 'none'; form-action 'none'; object-src 'none'",
        )
        self.end_headers()

    def _send(self, **data: Any) -> None:
        self.wfile.write((json.dumps(data, ensure_ascii=False) + "\n").encode())
        self.wfile.flush()

    def do_GET(self) -> None:
        if not self._local():
            self.send_error(HTTPStatus.FORBIDDEN)
        elif self.path == "/api/status":
            self._headers("application/json")
            self._send(missing=missing_keys())
        elif self.path in ASSETS:
            filename, mime = ASSETS[self.path]
            self._headers(mime)
            self.wfile.write(Path(__file__).with_name(filename).read_bytes())
        else:
            self.send_error(HTTPStatus.NOT_FOUND)

    def do_POST(self) -> None:
        # Drain small bodies even on rejected requests to avoid resetting the
        # connection before Windows has delivered the HTTP error response.
        try:
            size = int(self.headers.get("Content-Length", "0"))
        except ValueError:
            size = 0
        if not 0 < size <= 16384:
            self.send_error(HTTPStatus.BAD_REQUEST)
            return
        self.connection.settimeout(10)
        try:
            body = self.rfile.read(size)
        except TimeoutError:
            self.send_error(HTTPStatus.REQUEST_TIMEOUT)
            return
        if not self._local():
            self.send_error(HTTPStatus.FORBIDDEN)
            return
        if self.path != "/api/research":
            self.send_error(HTTPStatus.NOT_FOUND)
            return
        if self.headers.get_content_type() != "application/json":
            self.send_error(HTTPStatus.UNSUPPORTED_MEDIA_TYPE)
            return
        try:
            data = json.loads(body)
            if not isinstance(data, dict):
                raise TypeError
            query = data.get("query")
            language = data.get("language")
            depth = data.get("depth", "standard")
            if not isinstance(depth, str) or depth not in PROFILES:
                raise ValueError
            use_memory = data.get("use_memory", True)
            if not isinstance(use_memory, bool):
                raise TypeError
            if not isinstance(query, str) or not 1 <= len(query.strip()) <= 2000:
                raise ValueError
            if language is not None and language not in SUPPORTED_LANGUAGES:
                raise ValueError
        except ValueError, TypeError:
            self._headers("application/json", 400)
            self._send(
                error="Vérifiez la question, la langue et la profondeur du rapport."
            )
            return
        if missing_keys():
            self._headers("application/json", 503)
            self._send(error="Configurez les clés API puis redémarrez le serveur.")
            return
        if not busy.acquire(blocking=False):
            self._headers("application/json", 409)
            self._send(error="Une recherche est déjà en cours. Réessayez après sa fin.")
            return
        stage = ""

        def progress(name: str) -> None:
            nonlocal stage
            stage = name
            self._send(stage=name)

        try:
            self._headers("application/x-ndjson")
            result = run_research_pilot(
                query.strip(),
                language=language,
                output_format=None,
                on_stage=progress,
                use_memory=use_memory,
                depth=depth,
            )
            self._send(result=report_payload(result))
        except BrokenPipeError, ConnectionResetError:
            return
        except Exception as exc:  # noqa: BLE001 - sanitize upstream errors
            self._send(error=failure_message(exc, stage))
        finally:
            busy.release()


def main() -> None:
    parser = argparse.ArgumentParser(description="Start ResearchPilot on localhost")
    parser.add_argument("--port", type=int, default=8765)
    args = parser.parse_args()
    with ThreadingHTTPServer(("127.0.0.1", args.port), Handler) as server:
        print(f"ResearchPilot - http://127.0.0.1:{server.server_port}", flush=True)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass
