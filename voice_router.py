#!/usr/bin/env python3
"""
Voice router for a file-based multi-agent system.

Scheduled agents normally push text to Slack. This gives each agent a voice
instead, and falls back to text when the audio path fails for any reason.

Called as a shell command by the agent itself:

    python3 voice_router.py --persona coach --message "You said 10 applications. It's been 9 days."

Design constraint that drove everything here: this runs unattended. It must
never crash the job that called it, and a failure must still deliver the
message somehow. Audio is an upgrade, not a dependency.
"""

import argparse
import json
import logging
import os
import subprocess
import sys
import tempfile
import urllib.request
from pathlib import Path

SECRETS = Path.home() / ".yashos" / "secrets.env"
PERSONAS = Path(__file__).parent / "personas.json"
API = "https://api.elevenlabs.io/v1/text-to-speech"

log = logging.getLogger("voice_router")


def load_secrets(path=SECRETS):
    """Read KEY=value pairs. Not python-dotenv — one less dependency for a
    file we control the format of."""
    secrets = {}
    if not path.exists():
        log.warning("no secrets file at %s", path)
        return secrets
    for line in path.read_text().splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        k, _, v = line.partition("=")
        secrets[k.strip()] = v.strip()
    return secrets


def load_personas(path=PERSONAS):
    if not path.exists():
        log.warning("no persona map at %s — falling back to text", path)
        return {}
    return json.loads(path.read_text())


def speak(text, voice_id, api_key, model="eleven_turbo_v2_5"):
    """Generate speech and return the audio bytes.

    Raises on any failure. The caller decides what to do about it — this
    function does not get to decide the message goes undelivered.
    """
    req = urllib.request.Request(
        f"{API}/{voice_id}",
        data=json.dumps({"text": text, "model_id": model}).encode(),
        headers={
            "xi-api-key": api_key,
            "Content-Type": "application/json",
            "Accept": "audio/mpeg",
        },
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=30) as resp:
        return resp.read()


def play(audio_bytes):
    """Play through the OS. macOS only right now — afplay ships with the
    system, so no extra dependency."""
    with tempfile.NamedTemporaryFile(suffix=".mp3", delete=False) as f:
        f.write(audio_bytes)
        tmp = f.name
    try:
        subprocess.run(["afplay", tmp], check=True, timeout=120)
    finally:
        os.unlink(tmp)


def post_to_slack(text, webhook):
    """The fallback path. Also the original behaviour before any of this."""
    req = urllib.request.Request(
        webhook,
        data=json.dumps({"text": text}).encode(),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=10) as resp:
        return resp.status


def route(persona, message):
    """Try voice. On any failure, deliver as text and say why.

    Returns the channel actually used, so the caller can log it.
    """
    secrets = load_secrets()
    webhook = secrets.get("SLACK_LORE_WEBHOOK")
    api_key = secrets.get("ELEVENLABS_API_KEY")
    voices = load_personas()

    voice_id = voices.get(persona, {}).get("voice_id")

    problem = None
    if not api_key:
        problem = "no ELEVENLABS_API_KEY"
    elif not voice_id:
        problem = f"no voice mapped for persona '{persona}'"

    if problem is None:
        try:
            play(speak(message, voice_id, api_key))
            return "voice"
        except urllib.error.HTTPError as e:
            # 401 bad key, 429 out of credits, 5xx their side. All the same
            # to us at this point: the message still has to get through.
            problem = f"HTTP {e.code}"
        except Exception as e:
            problem = f"{type(e).__name__}: {e}"

    log.warning("voice unavailable (%s) — falling back to text", problem)
    if webhook:
        post_to_slack(f"[{persona}] {message}", webhook)
        return "text"

    # Nothing configured at all. Say so loudly rather than swallowing it.
    log.error("no delivery channel available; message dropped: %s", message)
    return "dropped"


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--persona", required=True)
    p.add_argument("--message", required=True)
    p.add_argument("--verbose", action="store_true")
    args = p.parse_args()

    logging.basicConfig(
        level=logging.DEBUG if args.verbose else logging.INFO,
        format="%(levelname)s %(name)s: %(message)s",
    )

    channel = route(args.persona, args.message)
    print(channel)

    # Exit non-zero only if nothing was delivered. A text fallback is a
    # success from the caller's point of view.
    sys.exit(0 if channel != "dropped" else 1)


if __name__ == "__main__":
    main()
