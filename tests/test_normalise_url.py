import pytest

from ingestion.adapters import IndicatorType
from pipeline.normalise import NormalisationError, normalise


def url(raw: str):
    return normalise(IndicatorType.URL, raw)


@pytest.mark.parametrize(
    ("raw", "value", "host", "port"),
    [
        ("http://a.example/", "http://a.example/", "a.example", None),
        ("HTTP://A.Example/Path", "http://a.example/Path", "a.example", None),  # path case kept
        ("http://a.example", "http://a.example/", "a.example", None),  # empty path becomes /
        ("http://a.example:80/x", "http://a.example/x", "a.example", None),  # default port
        ("https://a.example:443/x", "https://a.example/x", "a.example", None),
        ("ftp://files.example:21/a", "ftp://files.example/a", "files.example", None),
        ("https://a.example:8443/x", "https://a.example:8443/x", "a.example", 8443),
        ("http://a.example:/x", "http://a.example/x", "a.example", None),  # empty port
        ("http://a.example./x", "http://a.example/x", "a.example", None),  # trailing dot
        ("http://bücher.example/", "http://xn--bcher-kva.example/", "xn--bcher-kva.example", None),
        (
            "http://xn--bcher-kva.example/",
            "http://xn--bcher-kva.example/",
            "xn--bcher-kva.example",
            None,
        ),
        ("http://a.example/%7euser", "http://a.example/~user", "a.example", None),  # unreserved
        ("http://a.example/%2fx", "http://a.example/%2Fx", "a.example", None),  # reserved stays
        ("http://a.example/100%", "http://a.example/100%25", "a.example", None),  # stray percent
        ("http://a.example/ü", "http://a.example/%C3%BC", "a.example", None),
        ("http://a.example/x?b=2&a=1#frag", "http://a.example/x?b=2&a=1", "a.example", None),
        ("http://192.0.2.1/x", "http://192.0.2.1/x", "192.0.2.1", None),
        ("http://[2001:DB8::1]:8080/", "http://[2001:db8::1]:8080/", "2001:db8::1", 8080),
        ("http://[::ffff:192.0.2.1]/", "http://192.0.2.1/", "192.0.2.1", None),
        # The host is what follows the last "@", not the look-alike before it.
        (
            "http://good.example@evil.example/",
            "http://good.example@evil.example/",
            "evil.example",
            None,
        ),
        ("hxxp://a[.]example/x", "http://a.example/x", "a.example", None),
        ("hXXps://a[.]example/x", "https://a.example/x", "a.example", None),
        ("  http://a.example/  ", "http://a.example/", "a.example", None),
    ],
)
def test_canonical_form(raw: str, value: str, host: str, port: int | None) -> None:
    indicator = url(raw)
    assert (indicator.value, indicator.host, indicator.port) == (value, host, port)


@pytest.mark.parametrize(
    ("raw", "reason"),
    [
        ("", "empty"),
        ("   ", "empty"),
        ("a.example/path", "missing_scheme"),
        ("mailto:someone@a.example", "missing_host"),
        ("http:///path", "missing_host"),
        ("http://a.example/a b", "control_or_space"),
        ("http://a.exa\tmple/", "control_or_space"),  # urllib would silently drop the tab
        (
            "http://a.example/" + chr(0x202E) + "cod.exe",
            "control_or_space",
        ),  # right-to-left override
        ("http://evil.example\\@good.example/", "backslash"),  # browsers and urllib disagree
        ("http://a.example:99999/", "invalid_port"),
        ("http://a.example:0/", "invalid_port"),
        ("http://a.example:http/", "invalid_port"),
        ("http://2001:db8::1/", "invalid_authority"),  # IPv6 without brackets
        ("http://[2001:db8::1/", "invalid_authority"),
        ("http://[fe80::1%25eth0]/", "scoped_address"),
        ("http://*.example/", "invalid_label"),
        ("http://localhost/", "single_label"),
        ("http://010.1.1.1/", "numeric_tld"),  # octal-looking address: refused, not guessed
        ("http://" + "a" * 4100 + ".example/", "too_long"),
    ],
)
def test_rejected(raw: str, reason: str) -> None:
    with pytest.raises(NormalisationError) as excinfo:
        url(raw)
    assert excinfo.value.reason == reason
