import pytest

from ingestion.adapters import IndicatorType
from pipeline.normalise import NormalisationError, normalise


def ip(raw: str):
    return normalise(IndicatorType.IP, raw)


@pytest.mark.parametrize(
    ("raw", "value", "port"),
    [
        ("192.0.2.1", "192.0.2.1", None),
        ("198.51.100.23:443", "198.51.100.23", 443),  # ThreatFox ip:port
        ("2001:DB8:0:0::1", "2001:db8::1", None),  # compressed, lower case
        ("[2001:db8::5]:8443", "2001:db8::5", 8443),
        ("[2001:db8::5]", "2001:db8::5", None),
        ("::ffff:192.0.2.1", "192.0.2.1", None),  # IPv4-mapped becomes IPv4
        ("192[.]0[.]2[.]1", "192.0.2.1", None),  # defanged
        ("192.0.2.1[:]80", "192.0.2.1", 80),
    ],
)
def test_canonical_form(raw: str, value: str, port: int | None) -> None:
    indicator = ip(raw)
    assert (indicator.value, indicator.port) == (value, port)


@pytest.mark.parametrize(
    ("raw", "reason"),
    [
        ("", "empty"),
        ("010.1.1.1", "invalid_ip"),  # leading zero: octal in some parsers, refused
        ("3232235777", "invalid_ip"),  # integer form
        ("1.2.3", "invalid_ip"),  # short form
        ("0x7f.0.0.1", "invalid_ip"),  # hex form
        ("256.1.1.1", "invalid_ip"),
        ("a.example", "invalid_ip"),
        ("192.0.2.1:0", "invalid_port"),
        ("192.0.2.1:65536", "invalid_port"),
        ("192.0.2.1:", "invalid_port"),
        ("192.0.2.1:" + chr(0xFF18) + chr(0xFF10), "invalid_port"),  # full-width digits
        ("[2001:db8::5]:", "invalid_port"),
        ("[2001:db8::5", "invalid_authority"),
        ("fe80::1%eth0", "scoped_address"),
    ],
)
def test_rejected(raw: str, reason: str) -> None:
    with pytest.raises(NormalisationError) as excinfo:
        ip(raw)
    assert excinfo.value.reason == reason
