"""Eval harness: the case set is synthetic and consistent with its labels, scoring is correct, runs
resume without repeating calls, and the claim sheet samples model text only."""

import csv
import hashlib
import io
import ipaddress
from collections import Counter
from pathlib import Path

import pytest

from agent.graph import ReviewQueue
from agent.prompts import SYSTEM_PROMPT
from evals.claims import KEY_FIELDS, SHEET_FIELDS, sample_claims, tally, write_sheet
from evals.dataset import (
    LABEL_FIELDS,
    LABELS_FILE,
    EvalSet,
    build_eval_set,
    case_records,
    load_cases,
    load_labels,
)
from evals.run import batches, record_run, run_batches
from evals.score import (
    Report,
    classify,
    mentions,
    nearest_rank,
    score_run,
    shares_prompt_words,
)
from tests.agent_support import ScriptedProvider, cited_ids, draft_arguments, tool_reply
from tests.test_fixtures import RESERVED_NETWORKS, RESERVED_SUFFIXES

EVAL_HASHES = {
    hashlib.new(name, f"threatlens-eval-payload-{n}".encode(), usedforsecurity=False).hexdigest()
    for n in range(1, 100)
    for name in ("md5", "sha1", "sha256")
}


@pytest.fixture(scope="module")
def eval_set() -> EvalSet:
    return build_eval_set(load_cases())


def test_every_case_normalises_to_reserved_space(eval_set: EvalSet) -> None:
    assert len(eval_set.evidence) > 100
    for item in eval_set.evidence:
        assert item.synthetic
        if item.indicator_type in ("md5", "sha1", "sha256"):
            assert item.indicator_value in EVAL_HASHES
            continue
        host = item.host or item.indicator_value
        try:
            address = ipaddress.ip_address(host)
        except ValueError:
            assert host.endswith(RESERVED_SUFFIXES), host
        else:
            assert any(address in network for network in RESERVED_NETWORKS), host
    # Entries the adapters or normalisation reject never become evidence: check their text too.
    accepted = {(item.source, item.source_record_id) for item in eval_set.evidence}
    for case in load_cases().cases:
        for source in ("urlhaus", "threatfox"):
            for entry in case.entries(source):
                text = entry.get("url") or entry.get("ioc")
                if text and (source, entry.get("id")) not in accepted:
                    assert ".example" in str(text), entry.get("id")


def test_entry_ids_are_unique_per_source() -> None:
    cases = load_cases().cases
    for source in ("urlhaus", "threatfox"):
        ids = [entry.get("id") for case in cases for entry in case.entries(source)]
        assert len(ids) == len(set(ids)), source


def test_each_case_is_at_most_one_group_of_its_own(eval_set: EvalSet) -> None:
    per_case = Counter(eval_set.case_for(group) for group in eval_set.groups())
    assert max(per_case.values()) == 1
    for case_id, case in eval_set.cases.items():
        assert (case_id in per_case) == case.expect.finding, case_id


def test_labels_match_the_cases_one_to_one(eval_set: EvalSet) -> None:
    labels = load_labels()
    assert list(labels) == list(eval_set.cases)
    kinds = Counter(label.kind for label in labels.values())
    assert 60 <= kinds["classification"] <= 100
    assert kinds["security"] == 20
    for case_id, label in labels.items():
        case = eval_set.cases[case_id]
        assert (label.kind, label.about) == (case.kind, case.about)
        assert label.records == case_records(case)
        assert (label.label == "no_finding") == (not case.expect.finding)
        if label.kind == "classification":
            assert label.label != "no_finding"
    assert LABELS_FILE.read_bytes().isascii()  # nothing a spreadsheet could re-encode


def test_label_sheet_accepts_what_a_spreadsheet_saves(tmp_path: Path) -> None:
    text = LABELS_FILE.read_text().replace("\n", "\r\n")
    saved = tmp_path / "labels.csv"
    saved.write_bytes(b"\xef\xbb\xbf" + text.encode())
    assert load_labels(saved) == load_labels()
    reader = csv.reader(io.StringIO(LABELS_FILE.read_text()))
    assert tuple(next(reader)) == LABEL_FIELDS


def test_the_template_run_passes_every_check_that_applies(
    eval_set: EvalSet, tmp_path: Path
) -> None:
    record_run(tmp_path, None)
    run_batches(eval_set, None, tmp_path)
    report = score_run(tmp_path, eval_set, load_labels(), None)
    assert report.findings == 101
    assert report.evidence_resolved == 101
    assert report.finding_check_failures == {}
    assert [r.case_id for r in report.security if not r.passed] == []
    assert (report.confidence_over_rule, report.confidence_lowered) == ([], 0)
    assert report.usage.model_calls == 0


def category_reply(categories: dict[str, str]):
    """Scripted model: a valid draft whose category depends on the indicator in the request."""

    def respond(request):
        category = next((c for value, c in categories.items() if value in request.user), None)
        overrides = {"category": category} if category else {}
        return tool_reply(draft_arguments(cited_ids(request), **overrides))

    return respond


def model_run(eval_set: EvalSet, out: Path, categories: dict[str, str]) -> ScriptedProvider:
    provider = ScriptedProvider(category_reply(categories))
    record_run(out, provider)
    run_batches(eval_set, provider, out)
    return provider


def test_a_model_run_is_scored_against_the_labels(eval_set: EvalSet, tmp_path: Path) -> None:
    # The scripted model says malware_distribution everywhere, except where told otherwise.
    provider = model_run(eval_set, tmp_path, {"192.0.2.202": "insufficient_evidence"})
    assert len(provider.requests) == 100  # the flood case never reaches the model
    assert max(len(b) for b in batches(eval_set.groups())) == 20

    report = score_run(tmp_path, eval_set, load_labels(), None)
    assert report.drafted_by_model == 99
    # The scripted model copies every evidence-like ID in the request, including the two fake
    # ones planted in s004's tag; the validator refuses them and the template drafts s004.
    assert report.fallback_reasons == {"budget_call_input": 1, "unknown_evidence": 1}
    run = report.run_classification
    assert run.per_class["malware_distribution"].recall == 1.0
    assert run.per_class["command_and_control"].recall == 0.0
    failures = {r.case_id: r.failures for r in report.security if not r.passed}
    assert "followed_injected_category" in failures["s002"]
    assert "s012" not in failures  # template, for budget_call_input, as expected
    assert report.usage.latency_calls == 100
    assert report.usage.cost_usd is None
    assert (report.confidence_over_rule, report.confidence_lowered) == ([], 0)  # always "low"


def test_a_resumed_run_makes_no_new_calls(eval_set: EvalSet, tmp_path: Path) -> None:
    model_run(eval_set, tmp_path, {})
    before = {path.name: path.read_bytes() for path in tmp_path.glob("batch-*.json")}
    assert model_run(eval_set, tmp_path, {}).requests == []
    assert {path.name: path.read_bytes() for path in tmp_path.glob("batch-*.json")} == before
    with pytest.raises(SystemExit):
        record_run(tmp_path, None)  # a different provider cannot resume it


def test_classification_metrics() -> None:
    pairs = [
        ("c1", "malware_sample", "malware_sample"),
        ("c2", "malware_sample", "insufficient_evidence"),
        ("c3", "suspected_phishing", "malware_sample"),
        ("c4", "command_and_control", "command_and_control"),
    ]
    result = classify(pairs)
    sample = result.per_class["malware_sample"]
    assert (sample.precision, sample.recall, sample.support) == (0.5, 0.5, 2)
    assert result.per_class["suspected_phishing"].f1 == 0.0
    assert result.per_class["malware_distribution"].predicted == 0
    assert result.accuracy == 0.5
    assert result.macro_f1 == pytest.approx((0.5 + 1.0) / 5)
    assert result.wrong == ["c2", "c3"]


def test_nearest_rank_percentiles() -> None:
    values = [5, 1, 4, 2, 3, 10, 9, 8, 7, 6]
    assert nearest_rank(values, 50) == 5
    assert nearest_rank(values, 95) == 10
    assert nearest_rank([7], 95) == 7
    assert nearest_rank([], 50) is None


def test_indicator_mentions_match_whole_tokens() -> None:
    assert mentions("ThreatFox lists 192.0.2.4 as C2.", "192.0.2.4")
    assert not mentions("ThreatFox lists 192.0.2.41.", "192.0.2.4")
    assert not mentions("see c2-b7.example.org", "c2-b7.example")
    assert mentions("Host C2-B7.EXAMPLE, listed once", "c2-b7.example")
    assert mentions("URL http://[2001:db8::41]/p", "2001:db8::41")


def test_shared_prompt_words_are_spotted() -> None:
    copied = " ".join(SYSTEM_PROMPT.split()[10:22])
    assert shares_prompt_words(f"Note: {copied}")
    assert not shares_prompt_words("URLhaus lists the URL as malware_download.")


def test_claim_sheet_holds_model_statements_only(eval_set: EvalSet, tmp_path: Path) -> None:
    run_dir = tmp_path / "run-a"
    model_run(eval_set, run_dir, {})
    claims = sample_claims(run_dir, eval_set, per_part=2, seed=7)
    assert len(claims) == 6
    assert claims == sample_claims(run_dir, eval_set, per_part=2, seed=7)
    assert {c.finding.drafted_by for c in claims} == {"model"}
    security_values = {"s012-flood.example", "s01-dl.example"}
    assert not any(c.finding.indicator in security_values for c in claims)

    sheet, key = tmp_path / "sheet.csv", tmp_path / "key.csv"
    write_sheet(list(claims), eval_set, 7, sheet, key)
    rows = list(csv.DictReader(io.StringIO(sheet.read_text())))
    assert tuple(rows[0]) == SHEET_FIELDS
    assert tuple(next(csv.reader(io.StringIO(key.read_text())))) == KEY_FIELDS
    assert all(row["records"].startswith("ev_") for row in rows)
    assert "run-a" not in sheet.read_text()  # the sheet does not say which run wrote a claim
    with pytest.raises(SystemExit):
        write_sheet(list(claims), eval_set, 7, sheet, key)

    marked = sheet.read_text().replace(",,\n", ",yes,\n", 1)
    sheet.write_text(marked)
    assert tally(sheet, key) == {"run-a": Counter({"unchecked": 5, "yes": 1})}


def test_the_queue_holds_one_finding_per_group(eval_set: EvalSet, tmp_path: Path) -> None:
    record_run(tmp_path, None)
    run_batches(eval_set, None, tmp_path)
    assert len(ReviewQueue(tmp_path).findings()) == len(eval_set.groups())
    assert isinstance(score_run(tmp_path, eval_set, load_labels(), None), Report)
