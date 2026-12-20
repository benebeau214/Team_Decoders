"""Verify mock selection without making network requests."""

import json
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

import llm_client


@pytest.mark.parametrize("use_mock, expected", [(True, "mock"), (False, "real")])
def test_mode_is_selected_by_module_setting(monkeypatch, use_mock, expected):
    monkeypatch.setattr(llm_client, "USE_MOCK", use_mock)
    monkeypatch.setenv("USE_MOCK", "false" if use_mock else "true")
    monkeypatch.setattr(llm_client, "_mock_llm_call", lambda prompt: "mock")
    monkeypatch.setattr(llm_client, "_real_llm_call", lambda prompt: "real")

    assert llm_client.llm_call("prompt") == expected


@pytest.mark.parametrize("prompt", ["<report_text> 사용자 유형: 예비", "<note_text>demo</note_text>", "<clause_text>demo</clause_text>"])
def test_mock_preserves_existing_json_responses(monkeypatch, prompt):
    monkeypatch.setattr(llm_client, "USE_MOCK", True)
    result = llm_client.llm_call(prompt)
    assert result == llm_client._mock_llm_call(prompt)
    assert isinstance(json.loads(result), dict)


@pytest.mark.parametrize(
    "prompt, path",
    [
        ("<report_text> 사용자 유형: 예비", ("summary",)),
        ("<clause_text>demo</clause_text>", ("items", 0, "reason")),
    ],
)
def test_mock_free_text_is_marked(prompt, path):
    value = json.loads(llm_client._mock_llm_call(prompt))
    for key in path:
        value = value[key]
    assert value.startswith(llm_client.MOCK_MARKER)


def test_real_mode_requires_api_key_without_mock_fallback(monkeypatch):
    monkeypatch.setattr(llm_client, "USE_MOCK", False)
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    with pytest.raises(llm_client.LLMCallError, match="ANTHROPIC_API_KEY"):
        llm_client.llm_call("prompt")


def test_real_mode_sends_prompt_and_returns_text(monkeypatch):
    monkeypatch.setattr(llm_client, "USE_MOCK", False)
    monkeypatch.setenv("ANTHROPIC_API_KEY", "test-key")
    monkeypatch.setenv("ANTHROPIC_MODEL", "test-model")
    monkeypatch.setenv("ANTHROPIC_MAX_TOKENS", "256")
    sdk_factory = Mock()
    create_message = sdk_factory.return_value.messages.create
    create_message.return_value = SimpleNamespace(content=[
        SimpleNamespace(type="text", text=" hello"),
        SimpleNamespace(type="thinking"),
        SimpleNamespace(type="text", text=" world "),
    ])
    monkeypatch.setattr(llm_client.anthropic, "Anthropic", sdk_factory)

    assert llm_client.llm_call("example") == "hello world"
    sdk_factory.assert_called_once_with(api_key="test-key", timeout=30.0)
    create_message.assert_called_once_with(
        model="test-model",
        max_tokens=256,
        system=llm_client.SYSTEM_PROMPT,
        messages=[{"role": "user", "content": "example"}],
    )


def test_haiku_json_request_reserves_output_limit_for_text(monkeypatch):
    monkeypatch.setenv("ANTHROPIC_API_KEY", "test-key")
    monkeypatch.setenv("ANTHROPIC_MODEL", "claude-haiku-5-5")
    monkeypatch.setenv("ANTHROPIC_MAX_TOKENS", "8192")
    monkeypatch.delenv("ANTHROPIC_REPORT_MAX_TOKENS", raising=False)
    sdk_factory = Mock()
    create_message = sdk_factory.return_value.messages.create
    create_message.return_value = SimpleNamespace(
        stop_reason="max_tokens", content=[SimpleNamespace(type="thinking")]
    )
    monkeypatch.setattr(llm_client.anthropic, "Anthropic", sdk_factory)

    with pytest.raises(llm_client.LLMCallError, match="출력 토큰 한도"):
        llm_client._real_llm_call("<personalized_report> example")

    assert create_message.call_args.kwargs["thinking"] == {"type": "disabled"}
    assert create_message.call_args.kwargs["max_tokens"] == 8192
    assert "temperature" not in create_message.call_args.kwargs
    output_format = create_message.call_args.kwargs["output_config"]["format"]
    assert output_format["type"] == "json_schema"
    assert output_format["schema"]["required"] == ["summary", "review_items", "disclaimer"]
    review_item = output_format["schema"]["properties"]["review_items"]["items"]
    assert "evidence_ids" in review_item["properties"]
    assert "evidence" not in review_item["properties"]
