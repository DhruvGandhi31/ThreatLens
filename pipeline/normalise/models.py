from pydantic import BaseModel, ConfigDict

from ingestion.adapters.base import IndicatorType


class NormalisationError(ValueError):
    """The raw value is not a usable indicator. `reason` is a fixed code, never input text."""

    def __init__(self, reason: str) -> None:
        super().__init__(reason)
        self.reason = reason


class NormalisedIndicator(BaseModel):
    """Canonical form of one indicator. Built from text only: nothing is fetched or resolved."""

    model_config = ConfigDict(frozen=True)

    type: IndicatorType
    value: str
    host: str | None = None  # URLs only: canonical domain or IP address
    port: int | None = None  # explicit non-default URL port, or the port of an ip:port
