"""Review screen and API on this machine: python -m api --queue-dir review_queue

Serves the built screen (web/dist, from `npm run build` in web/) and the API at
http://127.0.0.1:8000. It listens on 127.0.0.1 only. Evidence comes from the frozen fixtures
(default) or the deployed DynamoDB table, as in the report job.
"""

import argparse
import sys
from collections.abc import Sequence
from pathlib import Path

import uvicorn

from agent.graph import ReviewQueue
from agent.run import evidence_index
from agent.tools import Toolbox
from api.app import create_app

WEB_DIR = Path(__file__).resolve().parent.parent / "web" / "dist"


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m api", description=__doc__)
    parser.add_argument("--queue-dir", type=Path, default=Path("review_queue"))
    parser.add_argument("--evidence", choices=("fixtures", "dynamodb"), default="fixtures")
    parser.add_argument("--port", type=int, default=8000)
    args = parser.parse_args(argv)

    web_dir = WEB_DIR if WEB_DIR.is_dir() else None
    if web_dir is None:
        print("No web/dist: serving the API only (npm run build in web/)", file=sys.stderr)
    app = create_app(ReviewQueue(args.queue_dir), Toolbox(evidence_index(args.evidence)), web_dir)
    uvicorn.run(app, host="127.0.0.1", port=args.port)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
