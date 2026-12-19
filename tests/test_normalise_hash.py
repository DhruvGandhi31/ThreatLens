import pytest

from ingestion.adapters import IndicatorType
from pipeline.normalise import NormalisationError, normalise
from pipeline.normalise.hashes import normalise_hash

MD5 = "1544bf8dbaef93598472c3f64d9115d3"
SHA1 = "feaf7ca23821c2c249d54a00c45501e298bc1ab1"
SHA256 = "acf1188e29aa23948c89ab09c1f08951f0c56b845c336a48805d7c13c2f62e35"


@pytest.mark.parametrize(
    ("kind", "raw", "value"),
    [
        (IndicatorType.MD5, MD5, MD5),
        (IndicatorType.MD5, f"  {MD5.upper()}  ", MD5),
        (IndicatorType.SHA1, SHA1.upper(), SHA1),
        (IndicatorType.SHA256, SHA256, SHA256),
    ],
)
def test_canonical_form(kind: IndicatorType, raw: str, value: str) -> None:
    assert normalise(kind, raw).value == value


@pytest.mark.parametrize(
    ("kind", "raw", "reason"),
    [
        (IndicatorType.MD5, "", "empty"),
        (IndicatorType.MD5, "z" * 32, "not_hex"),
        (IndicatorType.MD5, f"0x{MD5}", "not_hex"),
        (IndicatorType.MD5, f"{MD5[:16]} {MD5[16:]}", "not_hex"),
        (IndicatorType.MD5, SHA256, "wrong_length"),  # declared type and length disagree
        (IndicatorType.SHA256, MD5, "wrong_length"),
        (IndicatorType.SHA1, SHA1[:-1], "wrong_length"),
        # Digests of zero bytes match every empty file, so they are never indicators.
        (IndicatorType.MD5, "d41d8cd98f00b204e9800998ecf8427e", "empty_input_hash"),
        (IndicatorType.SHA1, "da39a3ee5e6b4b0d3255bfef95601890afd80709", "empty_input_hash"),
        (
            IndicatorType.SHA256,
            "e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855",
            "empty_input_hash",
        ),
    ],
)
def test_rejected(kind: IndicatorType, raw: str, reason: str) -> None:
    with pytest.raises(NormalisationError) as excinfo:
        normalise(kind, raw)
    assert excinfo.value.reason == reason


def test_non_hash_type_is_refused() -> None:
    with pytest.raises(NormalisationError) as excinfo:
        normalise_hash(IndicatorType.URL, MD5)
    assert excinfo.value.reason == "not_a_hash_type"
