# yashos-voice

A voice layer for file-based multi-agent systems.

Scheduled agents usually push text to Slack. Text is the wrong channel for something that needs to reach you while you're already doing something else. This gives each agent its own voice, and falls back to text when the audio path fails.

Built on the [ElevenLabs](https://elevenlabs.io) text-to-speech API.

---

## The design constraint

This runs unattended, called by a cron-scheduled agent. That drove every decision:

**It must never crash the caller.** A scheduled job that dies because a third-party API returned 429 is worse than no integration at all.

**A failure must still deliver the message.** Audio is an upgrade, not a dependency. If ElevenLabs is down, out of credits, or the key is wrong, the message goes out as Slack text instead — with the reason logged.

**Exit codes reflect delivery, not method.** A text fallback exits 0, because from the caller's perspective the message got through. Only a genuine drop exits 1.

---

## How it works

```
agent → voice_router.py → ElevenLabs API → afplay
                        ↓ (on any failure)
                          Slack webhook
```

```bash
python3 voice_router.py --persona coach --message "You said 10 applications. It's been 9 days."
```

Prints the channel actually used: `voice`, `text`, or `dropped`.

Each agent maps to a voice in `personas.json`:

```json
{
  "coach":  { "voice_id": "..." },
  "watcher":{ "voice_id": "..." }
}
```

---

## Setup

```bash
brew install uv          # optional, only for the official ElevenLabs MCP server
cp personas.example.json personas.json
```

Create `~/.yashos/secrets.env`:

```
ELEVENLABS_API_KEY=sk_...
SLACK_LORE_WEBHOOK=https://hooks.slack.com/services/...
```

Keep it outside the repo. `chmod 600`.

Get voice IDs from `GET /v1/voices`, and check model IDs against `GET /v1/models` rather than trusting documentation — model IDs get retired.

---

## What broke, and what I did about it

**Guessed a model ID from memory.** I wrote `eleven_turbo_v2_5` into the first draft without checking. It happened to be valid, but that was luck. Now the setup instructions say to verify against `/v1/models`, because a retired model ID would fail at 10am on a scheduled run with nobody watching.

**Malformed secrets file.** The key initially got appended as a bare value with no variable name — three times. The router's config loader silently skipped the malformed lines and fell through to the text path, which is correct behaviour, but the log said "no ELEVENLABS_API_KEY" rather than "found something unparseable." Distinguishing *missing* from *malformed* would have found it faster.

**Failure paths are only real if you force them.** The fallback was tested by pointing at an unmapped persona and confirming the log line, the Slack delivery, and the exit code. Untested error handling is decoration.

---

## Known limits

- **macOS only.** Playback uses `afplay`. Linux would need `ffplay` or `aplay`.
- **No retry.** A transient 5xx falls straight through to text. Deliberate for now — a scheduled alert is time-sensitive and a retry loop delays it. Worth revisiting if transient failures turn out to be common.
- **Free tier is 10k credits/month.** One ~200-character alert per day is roughly 6k. Running several agents daily will hit the ceiling, and the router will start falling back to text mid-month.
- **Playback is synchronous.** A long message blocks the calling agent.

---

## Why no dependencies

`urllib` instead of `requests`. Hand-rolled env parsing instead of `python-dotenv`. In an unattended job, every dependency is one more thing that can break while you're not watching. The whole thing runs on the standard library.
