"""Manual knowledge-index operations: python -m app.ingest."""
import argparse
import json
import sys

from app.services.retrieval import IndexNotReadyError, RetrievalService


def main() -> int:
    parser = argparse.ArgumentParser(description="ShopEase persistent knowledge index")
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("ingest", help="Build and activate the current KB index")
    commands.add_parser("status", help="Inspect the active persisted index")
    search = commands.add_parser("search", help="Retrieve context without calling an LLM")
    search.add_argument("question")
    search.add_argument("--top-k", type=int, default=None)
    args = parser.parse_args()
    service = RetrievalService()
    try:
        if args.command == "ingest":
            output = service.ingest()
        elif args.command == "status":
            output = service.status()
        else:
            output = [hit.model_dump() for hit in service.search(args.question, args.top_k)]
    except (IndexNotReadyError, ValueError) as exc:
        print(json.dumps({"error": {"code": "index_error", "message": str(exc)}}), file=sys.stderr)
        return 1
    except Exception:
        print(
            json.dumps({"error": {"code": "index_failure", "message": "Index operation failed; check storage and model availability."}}),
            file=sys.stderr,
        )
        return 1
    print(json.dumps(output, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
