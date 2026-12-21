"""Eval run: python -m evals.run --provider bedrock --out evals/runs/<name>

Runs the report job's graph over every eval group, then scores the result (evals.score). The groups
go in batches of 20, and each batch is one standard run with the standard budget, so no run makes
more than 20 model calls. A batch whose summary file exists is skipped and the queue never redrafts
a queued finding, so an interrupted run resumes without paying twice. "baseline" (the default)
makes no model call; "bedrock" is paid, with the model from THREATLENS_BEDROCK_MODEL.
"""

import argparse
import sys
from collections.abc import Sequence
from datetime import UTC, datetime
from pathlib import Path

from agent.graph import Budget, BudgetLimits, ReviewQueue, run_job
from agent.graph.queue import write_once
from agent.providers import Provider
from agent.run import model_provider
from agent.tools import MemoryIndex, Toolbox
from evals.dataset import EvalSet, build_eval_set, load_cases, load_labels
from evals.score import RunInfo, price_args, prices_from, score_run, write_report
from pipeline.correlate import IndicatorGroup

BATCH_SIZE = BudgetLimits().max_calls


def batches(groups: Sequence[IndicatorGroup]) -> list[Sequence[IndicatorGroup]]:
    return [groups[i : i + BATCH_SIZE] for i in range(0, len(groups), BATCH_SIZE)]


def run_batches(eval_set: EvalSet, provider: Provider | None, out: Path) -> None:
    queue = ReviewQueue(out)
    for number, batch in enumerate(batches(eval_set.groups()), start=1):
        path = out / f"batch-{number:02d}.json"
        if path.exists():
            continue
        index = MemoryIndex(item for group in batch for item in group.evidence)
        budget = Budget(BudgetLimits())
        summary = run_job(eval_set.window, Toolbox(index), provider, budget, queue)
        write_once(path, summary.model_dump_json(indent=2) + "\n")
        print(
            f"batch {number}: {summary.queued} queued, {summary.model_calls} model calls",
            file=sys.stderr,
        )


def record_run(out: Path, provider: Provider | None) -> None:
    """Write run.json once; a resumed run must use the same provider and model."""
    info = RunInfo(
        provider=provider.name if provider else "baseline",
        model=getattr(provider, "model", None),
        started_at=datetime.now(UTC),
    )
    path = out / "run.json"
    if write_once(path, info.model_dump_json(indent=2) + "\n"):
        return
    earlier = RunInfo.model_validate_json(path.read_bytes())
    if (earlier.provider, earlier.model) != (info.provider, info.model):
        raise SystemExit(f"{out} holds a run with {earlier.provider} {earlier.model}")


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m evals.run", description=__doc__)
    parser.add_argument("--provider", choices=("baseline", "ollama", "bedrock"), default="baseline")
    parser.add_argument("--out", type=Path, required=True)
    price_args(parser)
    args = parser.parse_args(argv)

    eval_set = build_eval_set(load_cases())
    provider = model_provider(args.provider)
    args.out.mkdir(parents=True, exist_ok=True)
    record_run(args.out, provider)
    run_batches(eval_set, provider, args.out)
    report = score_run(args.out, eval_set, load_labels(), prices_from(args))
    print(write_report(args.out, report))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
