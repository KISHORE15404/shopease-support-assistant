"""Check local HTTP liveness using the container's configured port."""
import os
import sys
from urllib.error import URLError
from urllib.request import ProxyHandler, build_opener


def main() -> int:
    try:
        port = int(os.environ.get("PORT", "8000"))
        opener = build_opener(ProxyHandler({}))
        with opener.open(f"http://127.0.0.1:{port}/health", timeout=4) as response:
            return 0 if response.status == 200 else 1
    except (OSError, URLError, ValueError):
        return 1


if __name__ == "__main__":
    sys.exit(main())
