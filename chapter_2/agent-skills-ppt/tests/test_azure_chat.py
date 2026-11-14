"""Regression tests for Azure OpenAI request construction."""

import demo


class _FakeCompletions:
    def __init__(self):
        self.calls = []

    def create(self, **kwargs):
        self.calls.append(kwargs)
        return "response"


class _FakeClient:
    def __init__(self, completions):
        self.chat = type("_Chat", (), {"completions": completions})()


def test_chat_uses_deployment_name_and_tools():
    completions = _FakeCompletions()
    response = demo.chat_with_tools(
        _FakeClient(completions), "presentation-agent", [{"role": "user", "content": "hi"}]
    )

    assert response == "response"
    request = completions.calls[0]
    assert request["model"] == "presentation-agent"
    assert request["tools"] == demo.TOOLS
    assert "temperature" not in request
    assert "reasoning_effort" not in request
