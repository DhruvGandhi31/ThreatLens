import pytest

from ingestion.adapters import IndicatorType
from pipeline.normalise import NormalisationError, normalise


def domain(raw: str) -> str:
    return normalise(IndicatorType.DOMAIN, raw).value


@pytest.mark.parametrize(
    ("raw", "value"),
    [
        ("example.com", "example.com"),
        ("Dl.Payload-Host.Example.", "dl.payload-host.example"),  # case and trailing dot
        ("bücher.example", "xn--bcher-kva.example"),
        ("BÜCHER.example", "xn--bcher-kva.example"),  # case-folded before punycode
        ("xn--bcher-kva.example", "xn--bcher-kva.example"),
        (
            "bücher" + chr(0x3002) + "example",
            "xn--bcher-kva.example",
        ),  # ideographic full stop as separator
        ("straße.example", "xn--strae-oqa.example"),  # IDNA 2008: not folded to "strasse"
        ("a_b.example", "a_b.example"),  # underscores appear in real listings: kept
        ("evil[.]example", "evil.example"),  # defanged
        ("  a.example  ", "a.example"),
        ("a" * 63 + ".example", "a" * 63 + ".example"),  # longest legal label
    ],
)
def test_canonical_form(raw: str, value: str) -> None:
    assert domain(raw) == value


@pytest.mark.parametrize(
    ("raw", "reason"),
    [
        ("", "empty"),
        ("192.0.2.1", "ip_not_domain"),
        ("localhost", "single_label"),
        ("a..example", "empty_label"),
        (".a.example", "empty_label"),
        ("a.example..", "empty_label"),
        ("*.example", "invalid_label"),
        ("-a.example", "invalid_label"),
        ("a-.example", "invalid_label"),
        ("a" * 64 + ".example", "invalid_label"),
        ("a.example:80", "invalid_label"),
        ("http://a.example/", "invalid_label"),
        ("a b.example", "control_or_space"),
        ("a" + chr(0x200B) + ".example", "control_or_space"),  # zero-width space
        ("1.2.3.999", "numeric_tld"),
        (".".join(["a" * 63] * 4) + ".example", "too_long"),
        ("xn--zz.example", "invalid_idn"),
    ],
)
def test_rejected(raw: str, reason: str) -> None:
    with pytest.raises(NormalisationError) as excinfo:
        domain(raw)
    assert excinfo.value.reason == reason
