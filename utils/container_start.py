"""Initialize persistent policy data, then run the single-worker HTTP server."""
import argparse
import json
import sys

from app.config import get_settings
from app.services.retrieval import RetrievalService


def main() -> int:
    parser = argparse.ArgumentParser(description="Initialize and serve ShopEase")
    parser.add_argument(
        "--skip-ingest", action="store_true",
        help="Start without ingestion; an existing compatible index must be present for chat.",
    )
    args = parser.parse_args()
    if not args.skip_ingest:
        try:
            manifest = RetrievalService(get_settings()).ingest()
        except Exception:
            print(json.dumps({
                "error": {
                    "code": "startup_index_error",
                    "message": "Policy initialization failed; check model access and writable persistent storage.",
                },
            }), file=sys.stderr)
            return 1
        print(json.dumps({
            "event": "policy_index_ready",
            "documents": manifest["documents"],
            "chunks": manifest["chunks"],
        }), flush=True)
    from app.__main__ import main as run_server

    run_server()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
