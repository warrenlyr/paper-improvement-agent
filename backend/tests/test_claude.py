from types import SimpleNamespace

import pytest
from pydantic import BaseModel

from app.agent.claude import ClaudeClient, ClaudeError


class Shape(BaseModel):
    name: str
    sides: int


class FakeMessages:
    def __init__(self, content):
        self._content = content
        self.kwargs = None

    async def create(self, **kwargs):
        self.kwargs = kwargs
        return SimpleNamespace(content=self._content)


def make_client(content):
    fake = SimpleNamespace(messages=FakeMessages(content))
    return ClaudeClient(api_key="k", model="m", client=fake), fake


async def test_complete_json_parses_forced_tool_use():
    block = SimpleNamespace(type="tool_use", input={"name": "triangle", "sides": 3})
    client, fake = make_client([block])
    result = await client.complete_json(system="s", user="u", output_model=Shape)
    assert result == Shape(name="triangle", sides=3)
    assert fake.messages.kwargs["tool_choice"] == {"type": "tool", "name": "emit"}
    assert fake.messages.kwargs["tools"][0]["input_schema"] == Shape.model_json_schema()


async def test_complete_json_raises_without_tool_use():
    client, _ = make_client([SimpleNamespace(type="text", text="sorry")])
    with pytest.raises(ClaudeError):
        await client.complete_json(system="s", user="u", output_model=Shape)
