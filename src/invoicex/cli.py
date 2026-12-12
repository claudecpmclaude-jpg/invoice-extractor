"""`invoicex extract FILE` prints the extraction and the validation result as JSON."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from .extractor import ClaudeExtractor, sniff_media_type
from .validation import needs_review, validate


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="invoicex")
    sub = parser.add_subparsers(dest="command", required=True)
    ex = sub.add_parser("extract", help="Extract one document and print JSON")
    ex.add_argument("path", type=Path)
    ex.add_argument("--model", default="claude-opus-5-5")
    serve = sub.add_parser("serve", help="Run the HTTP API")
    serve.add_argument("--host", default="127.0.0.1")
    serve.add_argument("--port", type=int, default=8000)
    args = parser.parse_args(argv)

    if args.command == "serve":
        import uvicorn

        from .api import create_app

        uvicorn.run(create_app(), host=args.host, port=args.port)
        return 0

    import anthropic

    data = args.path.read_bytes()
    result = ClaudeExtractor(anthropic.Anthropic(), args.model).extract(
        data, sniff_media_type(data)
    )
    issues = validate(result.invoice)
    json.dump(
        {
            "invoice": result.invoice.model_dump(mode="json"),
            "issues": [i.to_dict() for i in issues],
            "needs_review": needs_review(issues),
            "model": result.model,
        },
        sys.stdout,
        indent=2,
        ensure_ascii=False,
    )
    print()
    return 1 if needs_review(issues) else 0


if __name__ == "__main__":
    raise SystemExit(main())
