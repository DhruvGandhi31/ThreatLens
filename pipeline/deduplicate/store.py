"""DynamoDB evidence index. Every write is an idempotent, order-independent upsert.

One table, partition key `pk` and sort key `sk`:

- `pk=<indicator_id>, sk="META"`: the indicator (type, value, host) and the set of sources
  listing it.
- `pk=<indicator_id>, sk="EV#<evidence_id>"`: one feed record about it with its provenance, plus
  the first and last time it was retrieved and from which snapshot.

Retrieval times are compared in conditions, so processing an older snapshot after a newer one, or
the same snapshot twice, leaves the first and last values correct.
"""

from collections.abc import Mapping
from datetime import UTC, datetime
from typing import Literal, Protocol

from botocore.exceptions import ClientError

from pipeline.deduplicate.evidence import Evidence


class Table(Protocol):
    """The subset of a boto3 DynamoDB `Table` resource used here."""

    def update_item(self, **kwargs: object) -> Mapping[str, object]: ...


def timestamp(moment: datetime) -> str:
    """Fixed-width UTC text, so string comparison in DynamoDB is time comparison."""
    return moment.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%S.%fZ")


class EvidenceStore:
    def __init__(self, table: Table) -> None:
        self._table = table

    def write(self, evidence: Evidence) -> bool:
        """Upsert one piece of evidence. Returns True only if it was not stored before."""
        retrieved = timestamp(evidence.retrieved_at)
        evidence_key = {"pk": evidence.indicator_id, "sk": f"EV#{evidence.evidence_id}"}
        self._write_indicator(evidence)
        first = {"first_retrieved_at": retrieved, "first_snapshot_key": evidence.snapshot_key}
        replaced = self._update_if(
            evidence_key, {**first, **_evidence_fields(evidence)}, "first_retrieved_at", ">"
        )
        last = {"last_retrieved_at": retrieved, "last_snapshot_key": evidence.snapshot_key}
        self._update_if(evidence_key, last, "last_retrieved_at", "<")
        return replaced is not None and not replaced

    def _write_indicator(self, evidence: Evidence) -> None:
        expression, names, values = _set_expression(_indicator_fields(evidence))
        names["#sources"] = "sources"
        values[":source"] = {evidence.source}
        self._table.update_item(
            Key={"pk": evidence.indicator_id, "sk": "META"},
            UpdateExpression=f"{expression} ADD #sources :source",
            ExpressionAttributeNames=names,
            ExpressionAttributeValues=values,
        )

    def _update_if(
        self,
        key: dict[str, str],
        fields: dict[str, object],
        compare: str,
        operator: Literal["<", ">"],
    ) -> Mapping[str, object] | None:
        """Set `fields` if `compare` is not stored yet or `stored <operator> new` holds.

        Returns the replaced attributes (empty if the item was new), or None if nothing was
        written because the stored value already wins."""
        expression, names, values = _set_expression(fields)
        i = list(fields).index(compare)
        try:
            response = self._table.update_item(
                Key=key,
                UpdateExpression=expression,
                ConditionExpression=f"attribute_not_exists(#f{i}) OR #f{i} {operator} :v{i}",
                ExpressionAttributeNames=names,
                ExpressionAttributeValues=values,
                ReturnValues="UPDATED_OLD",
            )
        except ClientError as exc:
            if exc.response.get("Error", {}).get("Code") == "ConditionalCheckFailedException":
                return None
            raise
        attributes = response.get("Attributes")
        return attributes if isinstance(attributes, Mapping) else {}


def _set_expression(fields: dict[str, object]) -> tuple[str, dict[str, str], dict[str, object]]:
    """`SET #f0 = :v0, ...` with every name behind a placeholder (no reserved-word clashes)."""
    names = {f"#f{i}": name for i, name in enumerate(fields)}
    values = {f":v{i}": value for i, value in enumerate(fields.values())}
    assignments = ", ".join(f"#f{i} = :v{i}" for i in range(len(fields)))
    return f"SET {assignments}", names, values


def _indicator_fields(evidence: Evidence) -> dict[str, object]:
    return _present(
        {
            "indicator_id": evidence.indicator_id,
            "indicator_type": str(evidence.indicator_type),
            "indicator_value": evidence.indicator_value,
            "host": evidence.host,
        }
    )


def _evidence_fields(evidence: Evidence) -> dict[str, object]:
    return _present(
        {
            "evidence_id": evidence.evidence_id,
            "indicator_id": evidence.indicator_id,
            "indicator_type": str(evidence.indicator_type),
            "indicator_value": evidence.indicator_value,
            "host": evidence.host,
            "port": evidence.port,
            "source": evidence.source,
            "source_record_id": evidence.source_record_id,
            "content_hash": evidence.content_hash,
            "raw_value": evidence.raw_value,
            "observed_at": timestamp(evidence.observed_at),
            "synthetic": evidence.synthetic,
            "threat_type": evidence.threat_type,
            "malware": evidence.malware,
            "status": evidence.status,
            "confidence": evidence.confidence,
            "reporter": evidence.reporter,
            "tags": list(evidence.tags),
        }
    )


def _present(fields: dict[str, object]) -> dict[str, object]:
    return {name: value for name, value in fields.items() if value is not None}
