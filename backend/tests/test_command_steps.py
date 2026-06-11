from app.agent.models import IntentClassification, RewriteDraft
from app.agent.steps import classify_intent, command_steps, draft_rewrite


class FakeClaude:
    """Queue of pre-built outputs; records every call for prompt assertions."""

    def __init__(self, outputs):
        self.outputs = list(outputs)
        self.calls = []

    async def complete_json(self, *, system, user, output_model, max_tokens=2048):
        self.calls.append({"system": system, "user": user, "output_model": output_model})
        return self.outputs.pop(0)


async def test_classify_intent_prompt_carries_command_and_headings():
    expected = IntentClassification(intent="shorten", section_heading="Introduction")
    claude = FakeClaude([expected])
    out = await classify_intent(claude, "make the intro shorter", ["Introduction", "Methods"])
    assert out == expected
    call = claude.calls[0]
    assert "make the intro shorter" in call["user"]
    assert "Introduction" in call["user"] and "Methods" in call["user"]
    assert call["output_model"] is IntentClassification


async def test_draft_rewrite_prompt_has_tokens_and_rules():
    expected = RewriteDraft(new_text="Short. [[cit-1]]", anchor_map={"cit-1": "kept"})
    claude = FakeClaude([expected])
    out = await draft_rewrite(
        claude, "Long sentence [[cit-1]] more words.", "shorten this", ["cit-1"]
    )
    assert out.anchor_map == {"cit-1": "kept"}
    call = claude.calls[0]
    assert "[[cit-1]]" in call["user"]
    assert "shorten this" in call["user"]
    assert "token" in call["system"].lower()  # the keep-tokens-verbatim rule is stated


def test_command_steps_binds_client():
    steps = command_steps(FakeClaude([]))
    assert callable(steps.classify_intent) and callable(steps.draft_rewrite)
    assert callable(steps.extract_claims) and callable(steps.assess_relevance)
