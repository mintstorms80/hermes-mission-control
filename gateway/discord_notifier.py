"""gateway/discord_notifier.py

Discord webhook sender for the REACH agent gateway.

Reads ``DISCORD_WEBHOOK_URL`` from the environment (or a config dict supplied at
call time). Pushes TikTok Publishing Kits (``term``/``caption``/``hashtags``) as
a single Discord embed via a plain webhook POST. Pure stdlib (urllib), no SDK.

When no webhook URL is configured every send returns
``{"ok": False, "error": "discord not configured"}`` — it never raises, so it is
safe to wire in before the env var exists.
"""

import json
import os
import urllib.error
import urllib.request


def _config():
    """Resolve config from the environment (module-level default)."""
    return {"webhook_url": os.environ.get("DISCORD_WEBHOOK_URL", "").strip()}


def enabled(cfg=None):
    """True when a usable webhook URL is configured."""
    cfg = cfg or _config()
    return bool(cfg.get("webhook_url"))


def send_webhook(payload, cfg=None):
    """POST an arbitrary JSON payload to the Discord webhook."""
    cfg = cfg or _config()
    if not enabled(cfg):
        return {"ok": False, "error": "discord not configured"}
    data = json.dumps(payload).encode("utf-8")
    req = urllib.request.Request(
        cfg["webhook_url"], data=data,
        headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=30) as resp:
            code = resp.status
    except urllib.error.HTTPError as exc:
        return {"ok": False, "status": exc.code,
                "error": "HTTP %d" % exc.code}
    return {"ok": 200 <= code < 300, "status": code}


def send_kit(term, caption, hashtags, cfg=None):
    """Push a TikTok Publishing Kit as a Discord embed."""
    cfg = cfg or _config()
    if not enabled(cfg):
        return {"ok": False, "error": "discord not configured"}
    tags = ", ".join(hashtags) if isinstance(hashtags, list) else (hashtags or "")
    embed = {
        "title": "\U0001F4E6 TIKTOK PUBLISHING KIT",
        "color": 0x00D26A,
        "fields": [
            {"name": "\U0001F3AF Term", "value": str(term or "-"), "inline": False},
            {"name": "\U0001F4DD Caption", "value": str(caption or "-"), "inline": False},
            {"name": "\U0001F3F7 Hashtags", "value": tags or "-", "inline": False},
        ],
    }
    return send_webhook({"embeds": [embed]}, cfg)


if __name__ == "__main__":
    print("enabled:", enabled())
    print("status:",
          send_kit("test term", "test caption", ["#test", "#kit"]) if enabled()
          else "discord not configured")