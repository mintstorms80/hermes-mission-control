"""gateway/telegram_bot.py

Basic Telegram bot handler for the REACH agent gateway.

Reads ``TELEGRAM_BOT_TOKEN`` and ``TELEGRAM_CHAT_ID`` from the environment (or a
local config dict supplied at construction). Pure stdlib (urllib) — no
third-party dependency, consistent with the rest of the project. A cleaner
"skeleton" than a daemon: call ``BotHandler().poll()`` from a worker thread to
long-poll ``getUpdates``, or feed updates manually via ``handle_update()``.

When no token/chat_id is configured the handler reports ``disabled`` and every
send returns ``{"ok": False, "error": "telegram not configured"}`` — it never
raises, so wiring it up is safe even before env vars exist.
"""

import json
import os
import time
import urllib.parse
import urllib.request

API = "https://api.telegram.org/bot{token}/{method}"


def _config():
    """Resolve config from the environment (module-level default)."""
    return {
        "token": os.environ.get("TELEGRAM_BOT_TOKEN", "").strip(),
        "chat_id": os.environ.get("TELEGRAM_CHAT_ID", "").strip(),
    }


def enabled(cfg=None):
    """True when a usable token AND chat_id are configured."""
    cfg = cfg or _config()
    return bool(cfg.get("token") and cfg.get("chat_id"))


class BotHandler:
    """Long-poll / single-update Telegram handler for the gateway."""

    def __init__(self, cfg=None):
        self.cfg = cfg or _config()

    @property
    def enabled(self):
        return bool(self.cfg.get("token") and self.cfg.get("chat_id"))

    def _post(self, method, payload):
        """POST a JSON payload to a Telegram Bot API method."""
        url = API.format(token=self.cfg["token"], method=method)
        data = json.dumps(payload).encode("utf-8")
        req = urllib.request.Request(
            url, data=data, headers={"Content-Type": "application/json"})
        with urllib.request.urlopen(req, timeout=30) as resp:
            return json.loads(resp.read().decode("utf-8"))

    def get_updates(self, offset=0, timeout=25, limit=100):
        """Fetch the oldest 'limit' new updates, long-polling up to `timeout`s."""
        url = API.format(token=self.cfg["token"], method="getUpdates")
        url += "?" + urllib.parse.urlencode(
            {"offset": offset, "timeout": timeout, "limit": limit})
        req = urllib.request.Request(url)
        with urllib.request.urlopen(req, timeout=timeout + 10) as resp:
            return json.loads(resp.read().decode("utf-8"))

    def send_message(self, text, chat_id=None):
        """Send a plain HTML-formatted message to the configured (or given) chat."""
        if not self.enabled:
            return {"ok": False, "error": "telegram not configured"}
        chat = chat_id or self.cfg["chat_id"]
        return self._post("sendMessage",
                          {"chat_id": chat, "text": text, "parse_mode": "HTML"})

    def send_kit(self, term, caption, hashtags):
        """Push a TikTok Publishing Kit (term/caption/hashtags) as a message."""
        if not self.enabled:
            return {"ok": False, "error": "telegram not configured"}
        tags = ", ".join(hashtags) if isinstance(hashtags, list) else (hashtags or "")
        text = (
            "\U0001F4E6 <b>TIKTOK PUBLISHING KIT</b>\n\n"
            "\U0001F3AF <b>Term:</b> {term}\n"
            "\U0001F4DD <b>Caption:</b>\n{caption}\n\n"
            "\U0001F3F7 <b>Hashtags:</b> {tags}"
        ).format(term=term or "-", caption=caption or "-", tags=tags or "-")
        return self.send_message(text)

    def handle_update(self, update):
        """Dispatch a single Telegram update. Skeleton — extend per intent here
        (commands, replies, callback queries). Returns {ok, handled}."""
        msg = (update or {}).get("message") or {}
        return {"ok": True, "handled": bool(msg)}

    def poll(self, interval=2.0, timeout=25, max_updates=100):
        """Blocking long-poll loop. Runs forever; call from a worker thread.
        Advances the update offset so already-handled updates never re-fire."""
        offset = 0
        while True:
            try:
                res = self.get_updates(offset=offset, timeout=timeout,
                                       limit=max_updates)
                for upd in (res.get("result") or []):
                    self.handle_update(upd)
                    offset = max(offset, int(upd.get("update_id", 0)) + 1)
            except Exception as exc:  # connection error etc. -> keep looping
                print("[telegram] poll error: %s: %s" % (type(exc).__name__, exc))
            time.sleep(interval)


# Module-level conveniences mirroring discord_notifier, so a channel module can
# be called uniformly: `module.send_kit(...)` / `module.send_message(...)`.
def send_message(text, cfg=None):
    """Send a message via a default BotHandler (reads env config)."""
    return BotHandler(cfg or _config()).send_message(text)


def send_kit(term, caption, hashtags, cfg=None):
    """Push a TikTok Publishing Kit to Telegram via a default BotHandler."""
    return BotHandler(cfg or _config()).send_kit(term, caption, hashtags)


if __name__ == "__main__":
    h = BotHandler()
    print("enabled:", h.enabled)
    print("status:", h.send_message("REACH gateway online (config check)") if h.enabled
          else "telegram not configured")