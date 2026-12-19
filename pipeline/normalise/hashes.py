import hashlib
import re

from ingestion.adapters.base import IndicatorType
from pipeline.normalise.models import NormalisationError, NormalisedIndicator

_ALGORITHMS = {IndicatorType.MD5: "md5", IndicatorType.SHA1: "sha1", IndicatorType.SHA256: "sha256"}
_HEX = re.compile(r"[0-9a-f]+")
_HEX_LENGTHS = {
    kind: hashlib.new(name, usedforsecurity=False).digest_size * 2
    for kind, name in _ALGORITHMS.items()
}
# Hash of zero bytes: listing it would match every empty file, so it is never a usable indicator.
_EMPTY_INPUT = {
    kind: hashlib.new(name, b"", usedforsecurity=False).hexdigest()
    for kind, name in _ALGORITHMS.items()
}


def normalise_hash(kind: IndicatorType, raw: str) -> NormalisedIndicator:
    if kind not in _ALGORITHMS:
        raise NormalisationError("not_a_hash_type")
    text = raw.strip().lower()
    if not text:
        raise NormalisationError("empty")
    if not _HEX.fullmatch(text):
        raise NormalisationError("not_hex")
    if len(text) != _HEX_LENGTHS[kind]:
        raise NormalisationError("wrong_length")
    if text == _EMPTY_INPUT[kind]:
        raise NormalisationError("empty_input_hash")
    return NormalisedIndicator(type=kind, value=text)
