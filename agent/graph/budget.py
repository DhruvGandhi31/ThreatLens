"""Token and call budget for one run.

Before each model call, an upper-bound estimate of its input plus its output cap must fit in what is
left; a call that does not fit is not made and its group gets the baseline. The estimate counts
bytes, since a token covers at least one byte of text, plus a fixed allowance for the framing the
API adds. After each call the tokens the provider reports are recorded, so the run total is real.
"""

import json

from pydantic import BaseModel, ConfigDict, PositiveInt

from agent.providers import ModelRequest

PROMPT_OVERHEAD_TOKENS = 1_000  # message framing and the tool-use system prompt the API adds


class BudgetLimits(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    max_calls: PositiveInt = 20
    max_input_tokens_per_call: PositiveInt = 16_000
    max_output_tokens_per_call: PositiveInt = 2_048  # sent as max_tokens, so the API enforces it
    max_total_tokens: PositiveInt = 60_000


def estimate_input_tokens(request: ModelRequest) -> int:
    text = request.system + request.user + json.dumps(request.tool)
    return len(text.encode("utf-8")) + PROMPT_OVERHEAD_TOKENS


class Budget:
    def __init__(self, limits: BudgetLimits) -> None:
        self.limits = limits
        self.calls = 0
        self.input_tokens = 0
        self.output_tokens = 0

    def blocked_reason(self, request: ModelRequest) -> str | None:
        """Why this call may not be made, or None if it fits."""
        if self.calls >= self.limits.max_calls:
            return "budget_calls"
        estimate = estimate_input_tokens(request)
        if estimate > self.limits.max_input_tokens_per_call:
            return "budget_call_input"
        used = self.input_tokens + self.output_tokens
        if used + estimate + request.max_tokens > self.limits.max_total_tokens:
            return "budget_run_tokens"
        return None

    def record(self, input_tokens: int = 0, output_tokens: int = 0) -> None:
        """Count one call made, failed or not, with the tokens it reported."""
        self.calls += 1
        self.input_tokens += input_tokens
        self.output_tokens += output_tokens
