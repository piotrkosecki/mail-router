"""Check acceptance, replay, classification and actual SMTP delivery in a local Compose stack."""

import os
import time
from email import message_from_string, policy
from uuid import uuid4

import httpx
from dotenv import load_dotenv


def main() -> None:
    load_dotenv()
    base = f"http://127.0.0.1:{int(os.getenv('API_PORT', '8000'))}"
    mailhog = f"http://127.0.0.1:{int(os.getenv('MAILHOG_PORT', '8025'))}"
    key = str(uuid4())
    payload = {"email": f"test-{key}@example.com", "message": "Nie działa mi komputer"}
    headers = {"Idempotency-Key": key}
    if token := os.getenv("API_KEY"):
        headers["X-API-Key"] = token

    with httpx.Client(base_url=base, headers=headers, timeout=10, trust_env=False) as api:
        started = time.monotonic()
        result = api.post("/api/v1/route", json=payload)
        result.raise_for_status()
        assert result.status_code == 202
        job_id = result.json()["id"]
        path = result.headers["Location"]
        print(f"Accepted {job_id} in {time.monotonic() - started:.3f}s", flush=True)
        replay = api.post("/api/v1/route", json=payload)
        assert replay.status_code == 202 and replay.json() == result.json()
        deadline = started + int(os.getenv("SMOKE_TIMEOUT", "420"))
        while time.monotonic() < deadline:
            response = api.get(path)
            response.raise_for_status()
            status = response.json()
            if status["state"] in {"sent", "failed", "uncertain"}:
                break
            time.sleep(1)
        else:
            raise TimeoutError(f"Job {job_id} did not finish")
        assert status["state"] == "sent", status
        assert status["recipient"] == "help-desk@example.com" and not status["fallback"], status

    messages = httpx.get(f"{mailhog}/api/v2/messages?limit=100", trust_env=False, timeout=5)
    messages.raise_for_status()
    matches = [
        item
        for item in messages.json()["items"]
        if item["Content"]["Headers"].get("Message-ID", [""])[0].startswith(f"<{job_id}@")
    ]
    assert len(matches) == 1, f"Expected exactly one message, found {len(matches)}"
    mail = message_from_string(matches[0]["Raw"]["Data"], policy=policy.default)
    assert mail["Reply-To"] == payload["email"]
    assert mail["To"] == status["recipient"]
    assert mail.get_content().rstrip("\r\n") == payload["message"]
    print(f"Verified routing and MailHog delivery in {time.monotonic() - started:.2f}s")


if __name__ == "__main__":
    main()
