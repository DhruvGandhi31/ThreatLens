from ingestion.adapters.base import (
    FeedError,
    IndicatorType,
    ParseResult,
    Rejection,
    Snapshot,
    SourceAdapter,
    SourceName,
    SourceRecord,
)
from ingestion.adapters.threatfox import ThreatfoxAdapter
from ingestion.adapters.urlhaus import UrlhausAdapter

ADAPTERS: dict[SourceName, SourceAdapter] = {
    "urlhaus": UrlhausAdapter(),
    "threatfox": ThreatfoxAdapter(),
}

__all__ = [
    "ADAPTERS",
    "FeedError",
    "IndicatorType",
    "ParseResult",
    "Rejection",
    "Snapshot",
    "SourceAdapter",
    "SourceName",
    "SourceRecord",
    "ThreatfoxAdapter",
    "UrlhausAdapter",
]
