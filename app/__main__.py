import argparse
import json
import os
import sys
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

from .documents import InspectPdfs
from .evaluate import Evaluate
from .pipeline import ConnectDatabase, Ingest, PrepareContext, Search


def WriteOutput(value, filename=None):
    text = json.dumps(value, ensure_ascii=False, indent=2, default=str)
    if filename:
        path = Path(os.getenv("EVIDENCE_DIR", "/evidence")) / filename
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text + "\n", encoding="utf-8")
    print(text)


class RequestHandler(BaseHTTPRequestHandler):
    def Reply(self, status, value):
        body = json.dumps(value, ensure_ascii=False, default=str).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        if self.path != "/health":
            self.Reply(404, {"error": "Путь не найден"})
            return
        try:
            with ConnectDatabase() as connection:
                documents = connection.execute(
                    "SELECT count(*) AS n FROM documents"
                ).fetchone()["n"]
                chunks = connection.execute(
                    "SELECT count(*) AS n FROM chunks"
                ).fetchone()["n"]
            self.Reply(200, {
                "status": "ok",
                "documents": documents,
                "chunks": chunks,
            })
        except Exception as error:
            print(f"БД: {error}", file=sys.stderr, flush=True)
            self.Reply(503, {"error": "БД недоступна"})

    def do_POST(self):
        if self.path not in {"/context", "/search"}:
            self.Reply(404, {"error": "Путь не найден"})
            return
        try:
            length = int(self.headers.get("Content-Length", 0))
            if not 0 < length <= 16000:
                self.Reply(413, {"error": "Тело: 1–16000 байт"})
                return

            body = json.loads(self.rfile.read(length))
            if not isinstance(body, dict) or set(body) - {"question", "mode", "k"}:
                raise ValueError("Поля: question, mode, k")

            question = body.get("question")
            mode = body.get("mode", "hybrid")
            k = body.get("k", 5)
            if (
                not isinstance(question, str)
                or not isinstance(mode, str)
                or type(k) is not int
            ):
                raise ValueError("question, mode: str; k: int")

            handler = Search if self.path == "/search" else PrepareContext
            self.Reply(200, handler(question, mode=mode, k=k))
        except (ValueError, AttributeError) as error:
            self.Reply(400, {"error": str(error)})
        except Exception as error:
            print(f"Поиск: {error}", file=sys.stderr, flush=True)
            self.Reply(503, {"error": "Ошибка БД или E5"})


def Main():
    parser = argparse.ArgumentParser(description="PDF → контекст для LLM")
    parser.add_argument(
        "command",
        choices=["serve", "inspect", "ingest", "search", "context", "evaluate"],
    )
    parser.add_argument("question", nargs="?", default="Как вставить функцию в Excel?")
    parser.add_argument("--mode", choices=["vector", "text", "hybrid"], default="hybrid")
    parser.add_argument("--k", type=int, default=5)
    parser.add_argument("--data", default="/data")
    parser.add_argument("--save", help="Имя JSON в evidence")
    args = parser.parse_args()

    if args.save and (
        Path(args.save).name != args.save
        or "/" in args.save
        or "\\" in args.save
        or not args.save.endswith(".json")
    ):
        parser.error("--save: имя файла .json")

    if args.command == "serve":
        HTTPServer(("0.0.0.0", 8000), RequestHandler).serve_forever()
        return

    if args.command == "inspect":
        result = InspectPdfs(Path(args.data))
    elif args.command == "ingest":
        result = Ingest(Path(args.data))
    elif args.command == "search":
        result = Search(args.question, mode=args.mode, k=args.k)
    elif args.command == "context":
        result = PrepareContext(args.question, mode=args.mode, k=args.k)
    else:
        result = Evaluate()

    filename = args.save or ("metrics.json" if args.command == "evaluate" else None)
    WriteOutput(result, filename)
    if args.command == "ingest" and result["errors"]:
        sys.exit(1)


if __name__ == "__main__":
    Main()
