"""Streaming Responses client using only this app's authorized ChatGPT plan."""

import argparse
import json
import os
import time
import webbrowser

from . import auth
from .file_lock import locked


class PlanError(RuntimeError):
    pass


def status():
    data = auth._read()
    return {
        "signed_in": bool(auth.signed_in_as()),
        "account": auth.signed_in_as(),
        "client_id": (data.get("account") or {}).get("client_id"),
        "accounts": auth.saved_accounts(),
        "model": data.get("selected_model"),
        "billing": "ChatGPT plan",
        "manage_usage_url": "https://chatgpt.com/#settings/Usage",
    }


def _model(requested):
    chosen = requested or auth._read().get("selected_model")
    if chosen:
        return chosen
    models = auth.list_models()
    if not models:
        raise PlanError(
            "Your plan returned no available models. Continue with ChatGPT again."
        )
    chosen = models[0][1]
    with locked(auth.AUTH_FILE):
        data = auth._read()
        data["selected_model"] = chosen
        auth._write(data)
    return chosen


def _reserve_request():
    limit = int(os.getenv("CHATGPT_MAX_CALLS_PER_HOUR", "6"))
    path = auth.AUTH_FILE.with_name("chatgpt-request-times.json")
    with locked(path):
        try:
            times = json.loads(path.read_text())
        except (OSError, ValueError):
            times = []
        now = time.time()
        times = [t for t in times if isinstance(t, (int, float)) and now - t < 3600]
        if limit > 0 and len(times) >= limit:
            raise PlanError(
                "This app's hourly ChatGPT request cap is reached. Try later or adjust CHATGPT_MAX_CALLS_PER_HOUR in .env."
            )
        times.append(now)
        temporary = path.with_suffix(".tmp")
        temporary.write_text(json.dumps(times))
        os.replace(temporary, path)


def complete(system, user, model=None):
    from openai import APIError, OpenAI

    token = auth.access_token()
    if auth.PLAN_SCOPE not in (auth._read().get("tokens") or {}).get("scopes", []):
        raise auth.ChatGPTAuthError(
            "Continue with ChatGPT and approve plan usage first."
        )
    selected = _model(model)
    _reserve_request()
    client = OpenAI(
        api_key=token,
        base_url=auth.API_BASE,
        timeout=180,
        max_retries=0,
        organization=None,
        project=None,
    )
    # Do not inherit API billing organization/project settings.
    client.organization = None
    client.project = None
    parts = []
    completed = False
    try:
        with client.responses.create(
            model=selected,
            stream=True,
            store=False,
            instructions=system,
            input=[{"role": "user", "content": [{"type": "input_text", "text": user}]}],
        ) as stream:
            for event in stream:
                if event.type == "response.output_text.delta":
                    parts.append(event.delta)
                elif event.type == "response.completed":
                    completed = True
                elif event.type in ("response.failed", "response.incomplete", "error"):
                    raise PlanError(
                        "ChatGPT did not complete this response; no result was applied."
                    )
    except APIError as exc:
        code = getattr(exc, "code", None) or "request_failed"
        status_code = getattr(exc, "status_code", None)
        raise PlanError(
            f"ChatGPT plan request failed ({status_code or 'network'}, {code}). Check your sign-in and ChatGPT Settings > Usage. No API-key fallback was used."
        ) from None
    finally:
        client.close()
    if not completed or not "".join(parts).strip():
        raise PlanError("The ChatGPT stream ended without a completed text response.")
    return "".join(parts)


def main():
    parser = argparse.ArgumentParser(
        description="Use your ChatGPT Plus/Pro plan in this app"
    )
    parser.add_argument(
        "command", choices=["login", "switch", "status", "models", "logout", "test"]
    )
    args = parser.parse_args()
    try:
        if args.command in ("login", "switch"):

            def show(message):
                if message.startswith(auth.AUTHORIZE_URL):
                    print("Opening OpenAI sign-in in your browser...")
                    webbrowser.open(message)
                else:
                    print(message)

            print(
                "Connected:",
                auth.sign_in(say=show, port=0, new_account=args.command == "switch"),
            )
            models = auth.list_models()
            for index, (name, slug) in enumerate(models, 1):
                print(f"{index}. {name} ({slug})")
            if models:
                answer = input("Model number [1]: ").strip() or "1"
                selected = models[int(answer) - 1][1]
                with locked(auth.AUTH_FILE):
                    data = auth._read()
                    data["selected_model"] = selected
                    auth._write(data)
                print("Selected:", selected)
        elif args.command == "status":
            print(json.dumps(status(), indent=2))
        elif args.command == "models":
            for name, slug in auth.list_models():
                print(f"{name}: {slug}")
        elif args.command == "logout":
            print(auth.sign_out() or "Already signed out")
        else:
            print(complete("Reply exactly OK.", "Connection test."))
    except (auth.ChatGPTAuthError, PlanError, ValueError, IndexError) as exc:
        print(str(exc))
        raise SystemExit(1) from None
