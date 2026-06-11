"""Claude client: narrow typed steps (SYSTEM_DESIGN §4.1).

One method — complete_json — forces a tool call whose input schema is the
pydantic output model, so every LLM step is schema-validated at the boundary.
Claude never chooses control flow; callers own sequencing.
"""

from typing import TypeVar

import anthropic
from pydantic import BaseModel

T = TypeVar("T", bound=BaseModel)


class ClaudeError(Exception):
    """The API response did not contain the forced tool call."""


class ClaudeClient:
    def __init__(self, api_key: str, model: str, client=None):
        self._client = client or anthropic.AsyncAnthropic(api_key=api_key)
        self._model = model

    async def complete_json(
        self, *, system: str, user: str, output_model: type[T], max_tokens: int = 2048
    ) -> T:
        response = await self._client.messages.create(
            model=self._model,
            max_tokens=max_tokens,
            system=system,
            messages=[{"role": "user", "content": user}],
            tools=[
                {
                    "name": "emit",
                    "description": "Emit the structured result.",
                    "input_schema": output_model.model_json_schema(),
                }
            ],
            tool_choice={"type": "tool", "name": "emit"},
        )
        for block in response.content:
            if block.type == "tool_use":
                return output_model.model_validate(block.input)
        raise ClaudeError("no tool_use block in Claude response")
