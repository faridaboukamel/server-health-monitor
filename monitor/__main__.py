"""Command line: python -m monitor [run | check-config | seed]"""

import argparse
import logging
import os

import uvicorn
from pydantic import ValidationError

from .config import load_config
from .seed import seed
from .store import Store
from .web import create_app


def main() -> None:
    parser = argparse.ArgumentParser(prog="python -m monitor")
    parser.add_argument(
        "command", choices=["run", "check-config", "seed"], nargs="?", default="run"
    )
    parser.add_argument("--config", default=os.environ.get("CONFIG_PATH", "config.yml"))
    parser.add_argument("--db", default=os.environ.get("DB_PATH", "data/monitor.db"))
    parser.add_argument("--host", default=os.environ.get("HOST", "127.0.0.1"))
    parser.add_argument("--port", type=int, default=int(os.environ.get("PORT", 8000)))
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    logging.getLogger("httpx").setLevel(logging.WARNING)  # it would log the Slack webhook URL

    try:
        config = load_config(args.config)
    except (OSError, ValidationError) as error:
        raise SystemExit(f"Problem with {args.config}:\n{error}") from None

    if args.command == "check-config":
        print(f"{args.config} is valid: {len(config.monitors)} monitors")
    elif args.command == "seed":
        seed(config, Store(args.db))
        print("Sample data added.")
    else:
        app = create_app(config, Store(args.db))
        uvicorn.run(app, host=args.host, port=args.port, access_log=False)


if __name__ == "__main__":
    main()
