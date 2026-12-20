"""In-memory stand-ins for the S3, SQS and DynamoDB calls the pipeline makes.

Each fake accepts only the request shapes the code sends and fails on anything else, so a change
in those shapes breaks a test instead of passing silently. DynamoDB rules mirrored here: every
expression placeholder must be used, a failed condition raises ConditionalCheckFailedException,
and ReturnValues=UPDATED_OLD returns the prior values of the updated attributes only.
"""

import io
import re
from collections.abc import Mapping
from decimal import Decimal

from botocore.exceptions import ClientError

_UPDATE = re.compile(r"SET (?P<set>.+?)(?: ADD (?P<add_name>#\w+) (?P<add_value>:\w+))?")
_ASSIGN = re.compile(r"(#\w+) = (:\w+)")
_CONDITION = re.compile(r"attribute_not_exists\((#\w+)\) OR \1 ([<>]) (:\w+)")


def client_error(code: str, operation: str) -> ClientError:
    return ClientError({"Error": {"Code": code, "Message": code}}, operation)


class FakeS3:
    def __init__(self) -> None:
        self.objects: dict[tuple[str, str], bytes] = {}
        self.metadata: dict[tuple[str, str], dict[str, str]] = {}

    def put_object(
        self, *, Bucket: str, Key: str, Body: bytes, ContentType: str, Metadata: dict[str, str]
    ) -> dict[str, str]:
        assert ContentType == "application/json"
        self.objects[(Bucket, Key)] = Body
        self.metadata[(Bucket, Key)] = Metadata
        return {}

    def get_object(self, *, Bucket: str, Key: str) -> dict[str, object]:
        if (Bucket, Key) not in self.objects:
            raise client_error("NoSuchKey", "GetObject")
        body = self.objects[(Bucket, Key)]
        return {"Body": io.BytesIO(body), "ContentLength": len(body)}


class FakeQueue:
    def __init__(self) -> None:
        self.messages: list[tuple[str, str]] = []

    def send_message(self, *, QueueUrl: str, MessageBody: str) -> dict[str, str]:
        self.messages.append((QueueUrl, MessageBody))
        return {"MessageId": f"msg-{len(self.messages)}"}

    def as_event(self) -> dict[str, object]:
        """The queued messages as one SQS event for the normalise function."""
        return {
            "Records": [
                {"messageId": f"msg-{i}", "body": body, "eventSource": "aws:sqs"}
                for i, (_, body) in enumerate(self.messages, start=1)
            ]
        }


class FakeTable:
    def __init__(self) -> None:
        self.items: dict[tuple[str, str], dict[str, object]] = {}
        self.fail_with: str | None = None

    def update_item(
        self,
        *,
        Key: dict[str, str],
        UpdateExpression: str,
        ExpressionAttributeNames: dict[str, str],
        ExpressionAttributeValues: dict[str, object],
        ConditionExpression: str | None = None,
        ReturnValues: str | None = None,
    ) -> Mapping[str, object]:
        if self.fail_with:
            raise client_error(self.fail_with, "UpdateItem")
        assert set(Key) == {"pk", "sk"}
        assert ReturnValues in (None, "UPDATED_OLD")
        names, values = ExpressionAttributeNames, ExpressionAttributeValues
        update = _UPDATE.fullmatch(UpdateExpression)
        assert update, UpdateExpression
        assignments = [_ASSIGN.fullmatch(part) for part in update["set"].split(", ")]
        assert all(assignments), UpdateExpression
        used = {token for match in assignments if match for token in match.groups()}
        if update["add_name"]:
            used |= {update["add_name"], update["add_value"]}
        condition = _CONDITION.fullmatch(ConditionExpression) if ConditionExpression else None
        assert condition or ConditionExpression is None, ConditionExpression
        if condition:
            used |= {condition[1], condition[3]}
        if used != set(names) | set(values):
            raise client_error("ValidationException", "UpdateItem")  # unused or missing token

        item_key = (Key["pk"], Key["sk"])
        item = self.items.get(item_key)
        if condition and item is not None and names[condition[1]] in item:
            stored, new = item[names[condition[1]]], values[condition[3]]
            holds = stored < new if condition[2] == "<" else stored > new
            if not holds:
                raise client_error("ConditionalCheckFailedException", "UpdateItem")

        updated = dict(item or Key)
        changed = set()
        for match in assignments:
            if match:
                updated[names[match[1]]] = values[match[2]]
                changed.add(names[match[1]])
        if update["add_name"]:
            attribute = names[update["add_name"]]
            current, addition = updated.get(attribute, set()), values[update["add_value"]]
            assert isinstance(current, set) and isinstance(addition, set)
            updated[attribute] = current | addition
            changed.add(attribute)
        self.items[item_key] = updated

        if ReturnValues != "UPDATED_OLD" or item is None:
            return {}
        old = {name: item[name] for name in changed if name in item}
        return {"Attributes": old} if old else {}

    def partition(self, pk: str) -> dict[str, dict[str, object]]:
        return {sk: item for (p, sk), item in self.items.items() if p == pk}


_PLACEHOLDER = re.compile(r"[#:]\w+")


class FakeReadTable:
    """Scan and query over items a FakeTable holds, in the shapes DynamoIndex sends.

    As in DynamoDB, results come in pages (filters apply after paging, so a page can be empty yet
    have more to follow), numbers come back as Decimal, and every placeholder must be used.
    """

    page_size = 4

    def __init__(self, items: dict[tuple[str, str], dict[str, object]]) -> None:
        self.items = items
        self.requests = 0

    def scan(
        self,
        *,
        FilterExpression: str,
        ProjectionExpression: str,
        ExpressionAttributeNames: dict[str, str],
        ExpressionAttributeValues: dict[str, object],
        ExclusiveStartKey: dict[str, str] | None = None,
    ) -> dict[str, object]:
        assert FilterExpression == "begins_with(#sk, :ev) AND #first < :end AND #last >= :start"
        assert ProjectionExpression == "#pk"
        names, values = ExpressionAttributeNames, ExpressionAttributeValues
        self._check_placeholders([FilterExpression, ProjectionExpression], names, values)
        keys = sorted(self.items)
        page, last = self._page(keys, ExclusiveStartKey)
        rows = [
            {"pk": pk}
            for pk, sk in page
            if sk.startswith(str(values[":ev"])) and _in_window(self.items[(pk, sk)], values)
        ]
        return self._response(rows, last)

    def query(
        self,
        *,
        KeyConditionExpression: str,
        FilterExpression: str,
        ExpressionAttributeNames: dict[str, str],
        ExpressionAttributeValues: dict[str, object],
        ExclusiveStartKey: dict[str, str] | None = None,
    ) -> dict[str, object]:
        assert KeyConditionExpression == "#pk = :pk AND begins_with(#sk, :ev)"
        assert FilterExpression == "#first < :end AND #last >= :start"
        names, values = ExpressionAttributeNames, ExpressionAttributeValues
        self._check_placeholders([KeyConditionExpression, FilterExpression], names, values)
        keys = sorted(
            key
            for key in self.items
            if key[0] == values[":pk"] and key[1].startswith(str(values[":ev"]))
        )
        page, last = self._page(keys, ExclusiveStartKey)
        rows = [_as_dynamo(self.items[key]) for key in page if _in_window(self.items[key], values)]
        return self._response(rows, last)

    def _page(
        self, keys: list[tuple[str, str]], start: dict[str, str] | None
    ) -> tuple[list[tuple[str, str]], tuple[str, str] | None]:
        self.requests += 1
        first = keys.index((start["pk"], start["sk"])) + 1 if start else 0
        page = keys[first : first + self.page_size]
        more = first + self.page_size < len(keys)
        return page, page[-1] if more else None

    @staticmethod
    def _response(rows: list[dict[str, object]], last: tuple[str, str] | None) -> dict[str, object]:
        response: dict[str, object] = {"Items": rows}
        if last:
            response["LastEvaluatedKey"] = {"pk": last[0], "sk": last[1]}
        return response

    @staticmethod
    def _check_placeholders(
        expressions: list[str], names: dict[str, str], values: dict[str, object]
    ) -> None:
        used = {token for expression in expressions for token in _PLACEHOLDER.findall(expression)}
        if used != set(names) | set(values):
            raise client_error("ValidationException", "Query")


def _in_window(item: dict[str, object], values: dict[str, object]) -> bool:
    return str(item["first_retrieved_at"]) < str(values[":end"]) and str(
        item["last_retrieved_at"]
    ) >= str(values[":start"])


def _as_dynamo(item: dict[str, object]) -> dict[str, object]:
    """Numbers as boto3 returns them."""
    return {
        name: Decimal(value) if isinstance(value, int) and not isinstance(value, bool) else value
        for name, value in item.items()
    }
