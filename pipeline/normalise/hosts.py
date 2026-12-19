"""Domain and IP normalisation. Pure text processing: no DNS lookups, no connections."""

import ipaddress
import re

import idna

from ingestion.adapters.base import IndicatorType
from pipeline.normalise.models import NormalisationError, NormalisedIndicator
from pipeline.normalise.text import prepare

IPAddress = ipaddress.IPv4Address | ipaddress.IPv6Address

MAX_DOMAIN_LENGTH = 253
# LDH plus underscore: underscores are not valid hostnames but do appear in feed listings.
_ASCII_LABEL = re.compile(r"[a-z0-9_](?:[a-z0-9_-]{0,61}[a-z0-9_])?")
_BRACKETED = re.compile(r"\[([^\]]+)\](?::([0-9]*))?")


def normalise_domain(raw: str) -> NormalisedIndicator:
    return NormalisedIndicator(type=IndicatorType.DOMAIN, value=canonical_domain(prepare(raw)))


def normalise_ip(raw: str) -> NormalisedIndicator:
    """Accepts a bare address, `a.b.c.d:port` or `[v6]:port`."""
    address, port = _split_port(prepare(raw))
    return NormalisedIndicator(type=IndicatorType.IP, value=str(canonical_ip(address)), port=port)


def canonical_domain(text: str) -> str:
    """Lower-case A-label (punycode) form without a trailing dot."""
    if parse_ip(text) is not None:
        raise NormalisationError("ip_not_domain")
    try:
        mapped = idna.uts46_remap(text, std3_rules=False, transitional=False)
    except idna.IDNAError as exc:
        raise NormalisationError("invalid_idn") from exc
    labels = [_ascii_label(label) for label in mapped.removesuffix(".").split(".")]
    domain = ".".join(labels)
    if len(labels) < 2:
        raise NormalisationError("single_label")
    if len(domain) > MAX_DOMAIN_LENGTH:
        raise NormalisationError("too_long")
    if labels[-1].isdigit():
        raise NormalisationError("numeric_tld")
    return domain


def canonical_ip(text: str) -> IPAddress:
    """Strict parse (no octal, integer or short forms). IPv4-mapped IPv6 becomes IPv4."""
    if "%" in text:
        raise NormalisationError("scoped_address")
    address = parse_ip(text)
    if address is None:
        raise NormalisationError("invalid_ip")
    if isinstance(address, ipaddress.IPv6Address) and address.ipv4_mapped is not None:
        return address.ipv4_mapped
    return address


def parse_ip(text: str) -> IPAddress | None:
    try:
        return ipaddress.ip_address(text)
    except ValueError:
        return None


def parse_port(text: str) -> int:
    if not (text.isascii() and text.isdigit()) or len(text) > 5:
        raise NormalisationError("invalid_port")
    port = int(text)
    if not 1 <= port <= 65535:
        raise NormalisationError("invalid_port")
    return port


def split_bracketed(text: str) -> tuple[str, str | None]:
    """Split `[address]` or `[address]:port`; the port text may be empty."""
    match = _BRACKETED.fullmatch(text)
    if match is None:
        raise NormalisationError("invalid_authority")
    return match.group(1), match.group(2)


def _split_port(text: str) -> tuple[str, int | None]:
    if text.startswith("["):
        address, port_text = split_bracketed(text)
        return address, None if port_text is None else parse_port(port_text)
    if text.count(":") == 1:
        address, port_text = text.split(":")
        return address, parse_port(port_text)
    return text, None


def _ascii_label(label: str) -> str:
    if not label:
        raise NormalisationError("empty_label")
    if not label.isascii():
        try:
            return idna.alabel(label).decode("ascii")
        except idna.IDNAError as exc:
            raise NormalisationError("invalid_idn") from exc
    if not _ASCII_LABEL.fullmatch(label):
        raise NormalisationError("invalid_label")
    if label.startswith("xn--"):
        try:
            idna.ulabel(label)
        except idna.IDNAError as exc:
            raise NormalisationError("invalid_idn") from exc
    return label
