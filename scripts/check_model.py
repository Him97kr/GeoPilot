"""Find which Gemini models work with YOUR key right now (free-tier quota differs per model and project).

Usage:  python scripts/check_model.py
Reads GOOGLE_API_KEY from .env. Sends one tiny request per candidate model and prints OK or the real error.
"""
import os
import sys

import httpx
from dotenv import load_dotenv

load_dotenv()
KEY = os.getenv("GOOGLE_API_KEY", "").strip()
if not KEY:
    sys.exit("GOOGLE_API_KEY is not set. Put it in .env (no quotes, no spaces around '=').")

# Text models from your key's model list, cheapest/lightest first. Edit freely.
CANDIDATES = [
    "gemini-3.5-flash-lite",
    "gemini-3.1-flash-lite",
    "gemini-flash-lite-latest",
    "gemini-3.5-flash",
    "gemini-3.6-flash",
    "gemini-flash-latest",
]

BODY = {
    "contents": [{"role": "user", "parts": [{"text": "Reply with the single word: ok"}]}],
    "generationConfig": {"maxOutputTokens": 20},
}

working = []
for model in CANDIDATES:
    url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"
    try:
        r = httpx.post(url, params={"key": KEY}, json=BODY, timeout=60)
    except httpx.HTTPError as e:
        print(f"{model:28} NETWORK ERROR: {type(e).__name__}")
        continue
    if r.status_code == 200:
        print(f"{model:28} OK")
        working.append(model)
    else:
        try:
            err = r.json().get("error", {})
            msg = (err.get("message") or r.text).strip().replace("\n", " ")
        except ValueError:
            msg = r.text.strip().replace("\n", " ")
        print(f"{model:28} HTTP {r.status_code}: {msg[:160]}")

print()
if working:
    print(f"Set this in .env, then restart the server:\n  GEOPILOT_MODEL={working[0]}")
else:
    print(
        "No model worked. Read the errors above:\n"
        "  400/403 = key problem (wrong or restricted key)\n"
        "  402     = the key's project is on a paid plan with no credits left: create a key in a NEW project without billing\n"
        "  429     = no free quota right now (per-minute or per-day limit)"
    )
