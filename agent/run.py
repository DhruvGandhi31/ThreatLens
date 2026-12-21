"""Report job for one investigation window (a UTC day): python -m agent.run --day 2026-12-20

Evidence comes from the frozen fixtures (default) or the deployed DynamoDB table. The provider is
"baseline" (no model, the default), "ollama" (local) or "bedrock" (paid, Claude Sonnet 5.5 in the
AU region). Findings go to the review queue; the run summary is printed as JSON.
"""

import argparse
import os
from collections.abc import Sequence
from datetime import date
from pathlib import Path

from agent.graph import Budget, BudgetLimits, ReviewQueue, run_job
from agent.providers import BedrockProvider, OllamaProvider, Provider
from agent.tools import DynamoIndex, EvidenceIndex, MemoryIndex, Toolbox, Window, fixture_evidence

DEFAULT_TABLE = "threatlens-evidence"


def evidence_index(kind: str) -> EvidenceIndex:
    if kind == "fixtures":
        return MemoryIndex(fixture_evidence())
    import boto3  # only needed for the deployed table

    region = os.environ.get("AWS_REGION", "ap-southeast-2")
    table = boto3.resource("dynamodb", region_name=region).Table(
        os.environ.get("TABLE_NAME", DEFAULT_TABLE)
    )
    return DynamoIndex(table)


def model_provider(kind: str) -> Provider | None:
    if kind == "bedrock":
        return BedrockProvider.from_env()
    if kind == "ollama":
        return OllamaProvider.from_env()
    return None


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m agent.run", description=__doc__)
    parser.add_argument("--day", type=date.fromisoformat, required=True, help="UTC day, YYYY-MM-DD")
    parser.add_argument("--evidence", choices=("fixtures", "dynamodb"), default="fixtures")
    parser.add_argument("--provider", choices=("baseline", "ollama", "bedrock"), default="baseline")
    parser.add_argument("--queue-dir", type=Path, default=Path("review_queue"))
    parser.add_argument("--max-calls", type=int, default=BudgetLimits().max_calls)
    args = parser.parse_args(argv)

    summary = run_job(
        Window.day(args.day),
        Toolbox(evidence_index(args.evidence)),
        model_provider(args.provider),
        Budget(BudgetLimits(max_calls=args.max_calls)),
        ReviewQueue(args.queue_dir),
    )
    print(summary.model_dump_json(indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
