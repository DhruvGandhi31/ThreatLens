"""URL normalisation (RFC 3986 section 6.2.2 plus scheme-based port removal).

Pure text processing: the URL is never requested and its host is never resolved.
"""

import ipaddress
import re
import string
from urllib.parse import SplitResult, quote, urlsplit

from ingestion.adapters.base import IndicatorType
from pipeline.normalise.hosts import (
    canonical_domain,
    canonical_ip,
    parse_ip,
    parse_port,
    split_bracketed,
)
from pipeline.normalise.models import NormalisationError, NormalisedIndicator
from pipeline.normalise.text import prepare

_SCHEME = re.compile(r"[a-z][a-z0-9+.-]*")
_DEFAULT_PORTS = {"http": 80, "https": 443, "ftp": 21}
_PCT_TRIPLET = re.compile(r"%([0-9A-Fa-f]{2})")
_UNRESERVED = frozenset(string.ascii_letters + string.digits + "-._~")
_SUB_DELIMS = "!$&'()*+,;="
_PATH_SAFE = _SUB_DELIMS + ":@/"
_QUERY_SAFE = _PATH_SAFE + "?"
_USERINFO_SAFE = _SUB_DELIMS + ":"


def normalise_url(raw: str) -> NormalisedIndicator:
    text = prepare(raw)
    if "\\" in text:  # browsers read "\" as "/", urllib does not: refuse the ambiguity
        raise NormalisationError("backslash")
    parts = _split(text)
    scheme = parts.scheme.lower()
    if not _SCHEME.fullmatch(scheme):
        raise NormalisationError("missing_scheme")
    if not parts.netloc:
        raise NormalisationError("missing_host")
    userinfo, _, hostport = parts.netloc.rpartition("@")
    host, port = _host_and_port(hostport, scheme)
    authority = _authority(userinfo, host, port)
    path = _normalise_component(parts.path, _PATH_SAFE) or "/"
    query = _normalise_component(parts.query, _QUERY_SAFE)
    value = f"{scheme}://{authority}{path}" + (f"?{query}" if query else "")
    return NormalisedIndicator(type=IndicatorType.URL, value=value, host=host, port=port)


def _split(text: str) -> SplitResult:
    try:
        return urlsplit(text)
    except ValueError as exc:  # e.g. unbalanced IPv6 brackets
        raise NormalisationError("invalid_authority") from exc


def _host_and_port(hostport: str, scheme: str) -> tuple[str, int | None]:
    if hostport.startswith("["):
        host_text, port_text = split_bracketed(hostport)
        host = str(canonical_ip(host_text))
    else:
        host_text, _, port_text = hostport.partition(":")
        if ":" in port_text:  # an unbracketed IPv6 address
            raise NormalisationError("invalid_authority")
        host = _canonical_host(host_text)
    port = parse_port(port_text) if port_text else None
    return host, None if port == _DEFAULT_PORTS.get(scheme) else port


def _canonical_host(text: str) -> str:
    if not text:
        raise NormalisationError("missing_host")
    if parse_ip(text) is not None:
        return str(canonical_ip(text))
    return canonical_domain(text)


def _authority(userinfo: str, host: str, port: int | None) -> str:
    is_v6 = isinstance(parse_ip(host), ipaddress.IPv6Address)
    authority = f"[{host}]" if is_v6 else host
    if port is not None:
        authority += f":{port}"
    if userinfo:
        authority = f"{_normalise_component(userinfo, _USERINFO_SAFE)}@{authority}"
    return authority


def _normalise_component(text: str, safe: str) -> str:
    """Upper-case percent escapes, decode unreserved ones, encode everything else unsafe."""
    pieces = _PCT_TRIPLET.split(text)  # literal, hex, literal, hex, ...
    out: list[str] = []
    for index, piece in enumerate(pieces):
        if index % 2:
            char = chr(int(piece, 16))
            out.append(char if char in _UNRESERVED else f"%{piece.upper()}")
        else:
            out.append(quote(piece, safe=safe))
    return "".join(out)
