"""Ask a policy question without creating a stored conversation."""
import argparse
import json
import sys

from app.services.assistant import AssistantService
from app.services.llm import ProviderError
from app.services.retrieval import IndexNotReadyError


def main() -> int:
    parser = argparse.ArgumentParser(description="ShopEase grounded policy assistant")
    parser.add_argument("message")
    args = parser.parse_args()
    try:
        result = AssistantService().answer(args.message)
    except ValueError:
        error = {"code": "validation_error", "message": "Message must contain 1-1000 characters of nonempty text."}
    except IndexNotReadyError:
        error = {"code": "index_not_ready", "message": "Run knowledge ingestion before asking policy questions."}
    except ProviderError as exc:
        error = {"code": "provider_error", "message": str(exc)}
    except Exception:
        error = {"code": "assistant_error", "message": "The assistant could not complete the request."}
    else:
        print(result.model_dump_json(indent=2))
        return 0
    print(json.dumps({"error": error}), file=sys.stderr)
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
