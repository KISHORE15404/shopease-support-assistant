"""Run with python -m app."""
import uvicorn

from app.config import get_settings


def main() -> None:
    settings = get_settings()
    uvicorn.run("app.main:app", host=settings.host, port=settings.port, access_log=False)


if __name__ == "__main__":
    main()
