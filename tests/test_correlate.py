import pytest

from agent.tools import fixture_evidence
from ingestion.adapters.base import IndicatorType
from pipeline.correlate import correlate
from tests.agent_support import make_evidence


@pytest.fixture(scope="module")
def evidence():
    return fixture_evidence()


def test_fixture_evidence_groups_by_host_or_file(evidence):
    groups = {g.key: g for g in correlate(evidence)}
    assert len(evidence) == 14
    assert {key: len(g.evidence) for key, g in groups.items()} == {
        "file:1544bf8dbaef93598472c3f64d9115d3": 1,
        "file:17fe8c9d647d115a044b7c29d15605d466ac72310397547c2f552caff0395bae": 1,
        "host:198.51.100.23": 2,
        "host:2001:db8::7": 1,
        "host:203.0.113.45": 1,
        "host:c2-relay.test": 1,
        "host:cdn.mixed-case.example": 1,
        "host:dl.payload-host.example": 3,
        "host:login-verify.example.net": 1,
        "host:mixed.case.example": 1,
        "host:xn--bcher-download-gsb.example": 1,
    }


def test_url_domain_and_ip_on_one_host_share_a_group(evidence):
    groups = {g.key: g for g in correlate(evidence)}
    payload_host = groups["host:dl.payload-host.example"]
    assert payload_host.indicator_values == (
        "dl.payload-host.example",
        "http://dl.payload-host.example/bins/loader.sh",
    )
    assert payload_host.sources == {"urlhaus", "threatfox"}
    ip_host = groups["host:198.51.100.23"]
    assert {e.indicator_type for e in ip_host.evidence} == {IndicatorType.URL, IndicatorType.IP}


def test_matching_is_exact_with_no_parent_domain_roll_up():
    groups = correlate(
        [
            make_evidence("example.com", IndicatorType.DOMAIN, record_id="1"),
            make_evidence("sub.example.com", IndicatorType.DOMAIN, record_id="2"),
            make_evidence("http://sub.example.com/a", host="sub.example.com", record_id="3"),
        ]
    )
    assert [(g.key, len(g.evidence)) for g in groups] == [
        ("host:example.com", 1),
        ("host:sub.example.com", 2),
    ]


def test_groups_do_not_depend_on_input_order_or_repeats(evidence):
    assert correlate(reversed(evidence)) == correlate(evidence)
    assert correlate([*evidence, *evidence]) == correlate(evidence)


def test_subject_is_the_indicator_when_alone_else_the_host(evidence):
    groups = {g.key: g for g in correlate(evidence)}
    assert groups["host:cdn.mixed-case.example"].subject == (
        "http://cdn.mixed-case.example/Files/Invoice.pdf.exe"
    )
    assert groups["host:dl.payload-host.example"].subject == "dl.payload-host.example"
    assert groups["host:198.51.100.23"].subject == "198.51.100.23"


def test_url_evidence_without_a_host_is_refused():
    with pytest.raises(ValueError, match="without a host"):
        correlate([make_evidence(host=None)])
