"""Claim-check sheet: python -m evals.claims sample --run evals/runs/<a> --run evals/runs/<b>

A cited evidence ID proves the record exists, not that it supports the statement. `sample` draws
statements the model wrote (classification cases only, never template text), the same number of
facts, inferences and limitations from each run, and writes them, mixed together, to a sheet with
the records the model was shown. The sheet does not say which run wrote what; a separate key file
does. The owner marks each claim yes, partly or no. `tally` counts the marks per run.
"""

import argparse
import csv
import io
import random
from collections import Counter
from collections.abc import Sequence
from pathlib import Path
from typing import Literal

from pydantic import BaseModel

from agent.graph import ReviewQueue
from agent.graph.queue import write_once
from agent.schemas import Finding, finding_id
from evals.dataset import EVALS_DIR, EvalSet, ascii_text, build_eval_set, load_cases
from pipeline.deduplicate import Evidence

SHEET_FILE = EVALS_DIR / "claims_sheet.csv"
KEY_FILE = EVALS_DIR / "claims_key.csv"
SHEET_FIELDS = ("claim_id", "indicator", "part", "statement", "records", "supported", "note")
KEY_FIELDS = ("claim_id", "run", "finding_id", "part", "index")
PARTS = ("observed_facts", "inferences", "limitations")
MARKS = ("yes", "partly", "no")

Part = Literal["observed_facts", "inferences", "limitations"]


class Claim(BaseModel):
    run: str
    finding: Finding
    part: Part
    index: int

    @property
    def text(self) -> str:
        statements: tuple[str, ...] = getattr(self.finding, self.part)
        return statements[self.index]


def model_findings(run_dir: Path, eval_set: EvalSet) -> list[Finding]:
    """Model-drafted findings for classification cases, in a stable order."""
    queued = {f.finding_id: f for f in ReviewQueue(run_dir).findings()}
    found = []
    for group in eval_set.groups():
        case = eval_set.cases[eval_set.case_for(group)]
        finding = queued.get(finding_id(eval_set.window.job_id, group.key))
        if finding and finding.drafted_by == "model" and case.kind == "classification":
            found.append(finding)
    return found


def sample_claims(run_dir: Path, eval_set: EvalSet, per_part: int, seed: int) -> list[Claim]:
    rng = random.Random(f"{seed}:{run_dir.name}")  # noqa: S311 (a reproducible sample, not a secret)
    findings = model_findings(run_dir, eval_set)
    claims = []
    for part in PARTS:
        pool = [
            Claim(run=run_dir.name, finding=f, part=part, index=i)
            for f in findings
            for i in range(len(getattr(f, part)))
        ]
        claims += rng.sample(pool, min(per_part, len(pool)))
    return claims


def records_text(finding: Finding, evidence: dict[str, Evidence]) -> str:
    """The cited records, with the fields the model was shown, as plain ASCII."""
    parts = []
    for evidence_id in finding.evidence_ids:
        item = evidence[evidence_id]
        fields = [
            f"{item.source} {item.indicator_type} {item.indicator_value}",
            f"port {item.port}",
            f"threat type {item.threat_type}",
            f"malware {item.malware}",
            f"feed confidence {item.confidence}",
            f"tags {', '.join(item.tags) or 'none'}",
            f"listed {item.observed_at:%Y-%m-%d %H:%M} UTC",
            f"retrieved {item.retrieved_at:%Y-%m-%d %H:%M} UTC",
        ]
        if item.status is not None:
            fields.append(f"status at retrieval {item.status}")
        parts.append(f"{evidence_id}: " + " | ".join(fields))
    return ascii_text(" || ".join(parts))


def write_sheet(
    claims: list[Claim],
    eval_set: EvalSet,
    seed: int,
    sheet: Path = SHEET_FILE,
    key: Path = KEY_FILE,
) -> None:
    if sheet.exists() or key.exists():
        raise SystemExit(f"{sheet.name} or {key.name} exists already: a sheet is drawn once")
    random.Random(seed).shuffle(claims)  # noqa: S311 (hides which run wrote a claim; not a secret)
    evidence = {item.evidence_id: item for item in eval_set.evidence}
    sheet_rows: list[list[object]] = []
    key_rows: list[list[object]] = []
    for number, claim in enumerate(claims, start=1):
        claim_id = f"k{number:03d}"
        sheet_rows.append(
            [
                claim_id,
                ascii_text(claim.finding.indicator),
                claim.part,
                ascii_text(claim.text),
                records_text(claim.finding, evidence),
                "",
                "",
            ]
        )
        key_rows.append([claim_id, claim.run, claim.finding.finding_id, claim.part, claim.index])
    write_once(sheet, _csv_text(SHEET_FIELDS, sheet_rows))
    write_once(key, _csv_text(KEY_FIELDS, key_rows))


def _csv_text(fields: Sequence[str], rows: list[list[object]]) -> str:
    buffer = io.StringIO()
    writer = csv.writer(buffer, lineterminator="\n")
    writer.writerow(fields)
    writer.writerows(rows)
    return buffer.getvalue()


def _rows(path: Path) -> list[dict[str, str]]:
    return list(csv.DictReader(io.StringIO(path.read_text(encoding="utf-8-sig"))))


def tally(sheet: Path = SHEET_FILE, key: Path = KEY_FILE) -> dict[str, Counter[str]]:
    """Marks per run: yes, partly, no, or unchecked."""
    run_of = {row["claim_id"]: row["run"] for row in _rows(key)}
    counts: dict[str, Counter[str]] = {}
    for row in _rows(sheet):
        mark = row["supported"].strip().lower() or "unchecked"
        if mark not in (*MARKS, "unchecked"):
            raise ValueError(f"{row['claim_id']}: supported must be yes, partly or no")
        counts.setdefault(run_of[row["claim_id"]], Counter())[mark] += 1
    return counts


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m evals.claims", description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    sample = commands.add_parser("sample")
    sample.add_argument("--run", type=Path, action="append", required=True)
    sample.add_argument("--per-part", type=int, default=5, help="claims per part and run")
    sample.add_argument("--seed", type=int, default=20261222)
    commands.add_parser("tally")
    args = parser.parse_args(argv)

    if args.command == "tally":
        for run, counts in sorted(tally().items()):
            marks = ", ".join(f"{mark} {counts[mark]}" for mark in (*MARKS, "unchecked"))
            print(f"{run}: {marks}")
        return 0
    eval_set = build_eval_set(load_cases())
    claims = [c for run in args.run for c in sample_claims(run, eval_set, args.per_part, args.seed)]
    write_sheet(claims, eval_set, args.seed)
    print(f"{len(claims)} claims written to {SHEET_FILE.name}; key in {KEY_FILE.name}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
