"""Deterministic correlation: group evidence by the host or the file it is about.

A URL groups under its host, a domain or IP under its own value, and a file hash stands alone.
Matching is exact: no parent-domain roll-up, no fuzzy matching and no lookups, so the same evidence
always gives the same groups in the same order.
"""

from collections import defaultdict
from collections.abc import Iterable
from typing import Literal

from pydantic import BaseModel, ConfigDict

from ingestion.adapters.base import IndicatorType
from pipeline.deduplicate import Evidence

GroupKind = Literal["host", "file"]

_FILE_TYPES = frozenset({IndicatorType.MD5, IndicatorType.SHA1, IndicatorType.SHA256})


class IndicatorGroup(BaseModel):
    """Evidence about one host or one file, sorted by evidence ID."""

    model_config = ConfigDict(frozen=True)

    kind: GroupKind
    value: str
    evidence: tuple[Evidence, ...]

    @property
    def key(self) -> str:
        return f"{self.kind}:{self.value}"

    @property
    def evidence_ids(self) -> frozenset[str]:
        return frozenset(item.evidence_id for item in self.evidence)

    @property
    def indicator_values(self) -> tuple[str, ...]:
        return tuple(sorted({item.indicator_value for item in self.evidence}))

    @property
    def sources(self) -> frozenset[str]:
        return frozenset(item.source for item in self.evidence)

    @property
    def subject(self) -> str:
        """What a finding is about: the indicator itself if there is only one, else the host."""
        values = self.indicator_values
        return values[0] if len(values) == 1 else self.value


def group_of(evidence: Evidence) -> tuple[GroupKind, str]:
    if evidence.indicator_type in _FILE_TYPES:
        return "file", evidence.indicator_value
    if evidence.indicator_type is IndicatorType.URL:
        if evidence.host is None:
            raise ValueError("URL evidence without a host")
        return "host", evidence.host
    return "host", evidence.indicator_value


def correlate(evidence: Iterable[Evidence]) -> list[IndicatorGroup]:
    buckets: dict[tuple[GroupKind, str], dict[str, Evidence]] = defaultdict(dict)
    for item in evidence:
        buckets[group_of(item)][item.evidence_id] = item  # the same evidence counts once
    return [
        IndicatorGroup(kind=kind, value=value, evidence=tuple(items[i] for i in sorted(items)))
        for (kind, value), items in sorted(buckets.items())
    ]
