"""Check subscription-only inference and fail-closed stream handling without live AI calls."""

import json
import sys
from types import SimpleNamespace

import openai
import pytest

from app.chatgpt_plan import auth, client


def test_switch_cli_opens_normal_browser_and_requests_a_new_registration(monkeypatch):
    calls = []
    attempts = []

    def sign_in(**kwargs):
        attempts.append(kwargs["new_account"])
        kwargs["say"](auth.AUTHORIZE_URL + "?test=1")
        return "test@example.com"

    monkeypatch.setattr(sys, "argv", ["chatgpt-plan", "switch"])
    monkeypatch.setattr(auth, "sign_in", sign_in)
    monkeypatch.setattr(auth, "list_models", lambda: [])
    monkeypatch.setattr(client.webbrowser, "open", lambda url: calls.append(url))
    client.main()
    assert attempts == [True]
    assert calls == [auth.AUTHORIZE_URL + "?test=1"]


@pytest.fixture
def plan(monkeypatch, tmp_path):
    monkeypatch.setattr(auth, "AUTH_FILE", tmp_path / "auth.json")
    monkeypatch.setattr(auth, "access_token", lambda: "authorized-plan-token")
    monkeypatch.setattr(
        auth, "_read", lambda: {"tokens": {"scopes": [auth.PLAN_SCOPE]}}
    )
    monkeypatch.setattr(
        client, "_model", lambda requested: requested or "test-plan-model"
    )
    monkeypatch.setenv("OPENAI_API_KEY", "paid-api-key-must-never-be-used")
    monkeypatch.setenv("CHATGPT_MAX_CALLS_PER_HOUR", "6")
    events = [
        SimpleNamespace(type="response.output_text.delta", delta="OK"),
        SimpleNamespace(type="response.completed"),
    ]
    sent = {}

    class Stream:
        def __enter__(self):
            return iter(events)

        def __exit__(self, *args):
            return False

    class FakeClient:
        def __init__(self, **kwargs):
            sent["client"] = kwargs
            self.responses = SimpleNamespace(create=self.create)

        def create(self, **kwargs):
            sent["request"] = kwargs
            return Stream()

        def close(self):
            sent["closed"] = True

    monkeypatch.setattr(openai, "OpenAI", FakeClient)
    return sent, events


def test_subscription_requests_stream_without_api_billing_or_unsupported_settings(plan):
    sent, _ = plan
    assert client.complete("Instructions", "Evidence") == "OK"
    assert sent["client"]["api_key"] == "authorized-plan-token"
    assert sent["client"]["base_url"] == "https://api.openai.com/v1"
    assert sent["client"]["max_retries"] == 0
    assert sent["request"]["store"] is False
    assert sent["request"]["stream"] is True
    assert sent["request"]["instructions"] == "Instructions"
    assert (
        not {"temperature", "max_tokens", "max_output_tokens", "previous_response_id"}
        & sent["request"].keys()
    )
    assert sent["closed"] is True


@pytest.mark.parametrize(
    "ending", [None, "response.incomplete", "response.failed", "error"]
)
def test_an_incomplete_stream_never_becomes_a_successful_result(plan, ending):
    _, events = plan
    events.pop()
    if ending:
        events.append(SimpleNamespace(type=ending))
    with pytest.raises(client.PlanError):
        client.complete("Instructions", "Evidence")


def test_missing_plan_scope_cannot_use_an_inherited_paid_api_key(plan, monkeypatch):
    sent, _ = plan
    monkeypatch.setattr(auth, "_read", lambda: {"tokens": {"scopes": []}})
    with pytest.raises(auth.ChatGPTAuthError, match="approve plan usage"):
        client.complete("Instructions", "Evidence")
    assert "client" not in sent


def test_hourly_cap_persists_between_calls(plan, monkeypatch):
    monkeypatch.setenv("CHATGPT_MAX_CALLS_PER_HOUR", "1")
    assert client.complete("Instructions", "Evidence") == "OK"
    with pytest.raises(client.PlanError, match="hourly"):
        client.complete("Instructions", "Evidence")


def test_windows_credential_storage_does_not_contain_the_token(tmp_path):
    from app.chatgpt_plan.secure_storage import protect, unprotect

    record = {"tokens": {"access_token": "sensitive-test-token"}}
    encrypted = protect(record)
    if encrypted.get("protection") == "windows-dpapi":
        assert "sensitive-test-token" not in json.dumps(encrypted)
    assert unprotect(encrypted) == record
