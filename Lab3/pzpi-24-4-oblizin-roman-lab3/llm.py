import json
import os
import re
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

from fastapi import HTTPException


def explain_command(command, events):
    api_key = os.getenv("GEMINI_API_KEY")
    if not api_key:
        raise HTTPException(503, "Gemini API key is not configured")
    model = os.getenv("PETFEEDER_GEMINI_MODEL", "gemini-3.8-flash")
    if not re.fullmatch(r"[A-Za-z0-9._-]+", model):
        raise HTTPException(500, "Invalid Gemini model name")
    prompt = (
        "Українською коротко поясни результат годування. "
        "Не пропонуй змінювати раціон і не давай ветеринарних порад. "
        f"Запланована маса: {command.requested_grams} г. "
        f"Фактична маса: {command.actual_grams} г. "
        f"Стан: {command.status}. "
        f"Причина: {command.failure_reason or 'немає'}. "
        f"Події: {', '.join(event.event_type for event in events) or 'немає'}."
    )
    payload = {"contents": [{"parts": [{"text": prompt}]}]}
    url = (
        "https://generativelanguage.googleapis.com/v1beta/models/"
        f"{model}:generateContent"
    )
    request = Request(
        url,
        data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
        headers={
            "Content-Type": "application/json",
            "x-goog-api-key": api_key,
        },
        method="POST",
    )
    try:
        with urlopen(request, timeout=15) as response:
            result = json.load(response)
        parts = result["candidates"][0]["content"]["parts"]
        explanation = "".join(part.get("text", "") for part in parts).strip()
        if not explanation:
            raise ValueError("Empty Gemini response")
        return explanation
    except (HTTPError, URLError, KeyError, IndexError, ValueError) as exc:
        raise HTTPException(502, "Gemini explanation is unavailable") from exc
