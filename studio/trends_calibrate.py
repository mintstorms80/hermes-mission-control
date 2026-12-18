#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Калибрационен харнес за vision разбора на таба Trends.

Същата методология като всичко останало в проекта: ПРОВЕРЯВАЙ ВХОДА,
ПРЕДИ ДА ВЯРВАШ НА ИЗХОДА. За vision аналогът на „критикът не получава
черновата" (62 входни токена) е: *стигат ли пикселите до модела* и
*съвпада ли извлеченото с това, което е на екрана*.

Използва същия транспорт като server.py (_router_call), за да говори
същия диалект, който loop.py вече използва. Не изисква дашборд сървъра —
само рутера OmniRoute (localhost:20128).

Употреба:
    python studio/trends_calibrate.py shot.png --source search
    python studio/trends_calibrate.py shot.png --expect ground_truth.json \
        --model auto/vision --router http://localhost:20128/v1

Изход (по един TERM ред):
    [OK|DIFF|NULL] term=<term>  vol=...  grow=... cap=.. cr=...
и накрая редове INPUT/OUTPUT с токените от рутера.

--expect е JSON с истината от реалния екран (термин -> очаквани полета).
Без --expect харнесът печата само извлеченото — виждаш го и сравняваш сам,
както спецификацията иска (стойността до миниатюрата ПРЕДИ запис).
"""

import argparse
import base64
import json
import os
import re
import sys
import time
import urllib.request

DEFAULT_ROUTER = os.environ.get("HMC_ROUTER_URL", "http://localhost:20128/v1")
KEY_ENV = "OMNIROUTE_API_KEY"

# auto/vision резолвва в този рутер до openai/gpt-oss-120b — ТЕКСТОВ модел,
# който не вижда пиксели („I can't see the screenshot", tokens-in ~491).
# Калибриран на 13.08.2026 срещу реални TikTok скрийншоти:
# gemini/gemini-3.5-flash чете числата коректно (tokens-in ~1501 = image подаден).
DEFAULT_VISION_MODEL = os.environ.get("HMC_TRENDS_VISION_MODEL", "gemini/gemini-3.5-flash")

# Същият промпт, който живее в server.py (TRENDS_VISION_PROMPT) — ОРИГИНАЛНИЯТ.
# Всяко „изостряне" срещу UI боклука регресира cap/creators/related (A/B 13.08).
# Ако го сменяш тук за експеримент, промени го И там — те са едно и също нещо.
TRENDS_VISION_PROMPT = (
    "Ти разчиташ скрийншот от TikTok Creator Search Insights и връщаш САМО валиден "
    "JSON с ключ \"terms\" - масив от обекти с полета: term (string), "
    "volume (int, в бройки, не '47.6K'), growth_pct (number), growth_capped (bool, "
    "true когато пише '1000%+'), creators (int), related (масив от string). "
    "Ако някоя цифра не се чете, остави null. Не добавяй друг текст извън JSON-а."
)


class RouterError(RuntimeError):
    pass


def _call(payload, router, timeout=180):
    """Мини-_router_call от server.py + SSE обработка и usage за входната порта.

    Рутерът отговаря със SSE поток дори при stream:false. Токените идват в
    `: x-omniroute-tokens-in/out` коментарни редове; моделът в
    `: x-omniroute-model=`. Без тази обработка json.loads пада (JSONDecodeError).
    """
    key = os.environ.get(KEY_ENV, os.environ.get("OMNI_API_KEY", ""))
    headers = {"Content-Type": "application/json"}
    if key:
        headers["Authorization"] = "Bearer " + key
    url = router.rstrip("/") + "/chat/completions"
    req = urllib.request.Request(
        url, data=json.dumps(payload).encode("utf-8"), headers=headers, method="POST")
    t0 = time.time()
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        raw = resp.read().decode("utf-8", "replace")

    # Възстановява данните от SSE поток, ако рутерът стриймна без да го питаме.
    if raw.lstrip().startswith("data:"):
        merged, usage, finish, resolved = [], {}, "", "?"
        for line in raw.splitlines():
            line = line.strip()
            if line.startswith("data: "):
                d = line[6:]
                if d in ("[DONE]", ""):
                    continue
                try:
                    obj = json.loads(d)
                except ValueError:
                    continue
                for ch in obj.get("choices", []):
                    piece = (ch.get("delta") or {}).get("content")
                    if piece:
                        merged.append(piece)
                    fr = ch.get("finish_reason")
                    if fr:
                        finish = fr
                if obj.get("usage"):
                    usage.update(obj["usage"])
            elif line.startswith(": x-omniroute-model="):
                resolved = line.split("=", 1)[1]
            elif line.startswith(": x-omniroute-tokens-"):
                k, v = line.split("=", 1)
                usage[k.split("-")[-1]] = v
        data = {"choices": [{"message": {"content": "".join(merged)},
                             "finish_reason": finish}],
                "usage": usage}
        data["_resolved_model"] = resolved
        return data, round(time.time() - t0, 1)

    data = json.loads(raw)
    return data, round(time.time() - t0, 1)


def _extract_terms(content):
    content = re.sub(r"```[a-zA-Z]*", "", content).strip().strip("`")
    try:
        parsed = json.loads(content)
    except (ValueError, TypeError):
        m = re.search(r"\{.*\}", content, re.DOTALL)
        parsed = json.loads(m.group(0)) if m else {"terms": []}
    terms = parsed.get("terms") if isinstance(parsed, dict) else []
    return terms if isinstance(terms, list) else []


def _norm(v):
    """За сравнение на полета: строки => trim, инти => като е, None => ''."""
    if v is None:
        return ""
    return str(v).strip().lower()


def main():
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("image", help="път до реален скрийншот (png/jpg)")
    ap.add_argument("--source", default="suggested",
                    choices=["suggested", "trending", "search", "topic_detail"])
    ap.add_argument("--expect", help="JSON с истината от екрана (термин -> полета)")
    ap.add_argument("--model", default=DEFAULT_VISION_MODEL)
    ap.add_argument("--router", default=DEFAULT_ROUTER)
    ap.add_argument("--max-tokens", type=int, default=4000)
    ap.add_argument("--raw", action="store_true", help="печатай суровия отговор на модела")
    args = ap.parse_args()

    path = os.path.abspath(args.image)
    if not os.path.isfile(path):
        print("ГРЕШКА: файлът не съществува: %s" % path, file=sys.stderr)
        return 2
    mime = "image/png" if path.lower().endswith(".png") else "image/jpeg"
    with open(path, "rb") as f:
        b64 = base64.b64encode(f.read()).decode("ascii")
    print("ИЗОБРАЖЕНИЕ: %s (%d KB, %s)" % (path, len(b64) // 1024, mime))

    msg = TRENDS_VISION_PROMPT
    payload = {
        "model": args.model,
        "messages": [{
            "role": "user",
            "content": [
                {"type": "text", "text": msg},
                {"type": "image_url", "image_url": {"url": "data:%s;base64,%s" % (mime, b64)}},
            ],
        }],
        "temperature": 0.0,
        "max_tokens": args.max_tokens,
    }

    try:
        data, elapsed = _call(payload, args.router, timeout=args.max_tokens * 3)
    except Exception as exc:  # noqa: BLE001
        print("ГРЕШКА към рутера (%s): %s: %s" % (args.router, type(exc).__name__, exc))
        print("  Входът НЕ Е потвърден — не доверявай нищо долу.")
        return 1

    choices = data.get("choices") or []
    content = ""
    for ch in choices:
        content += (ch.get("message") or {}).get("content") or ""
    usage = dict(data.get("usage") or {})
    usage["elapsed_s"] = elapsed
    finish = (choices[0].get("finish_reason") or "") if choices else ""

    if not content.strip():
        print("ПРЕДУПРЕЖДЕНИЕ: моделът върна ПРАЗЕН отговор (HTTP 200).")
        print("  Същият симптом като 'alias съществува, но route-ът зад него е мъртъв' "
              "в loop.py. Провери --model (%s)." % args.model)

    # ИНПУТНА ПРОВЕРКА — сърцето на калибрирането.
    pin = usage.get("prompt_tokens")
    print("ВХОД (prompt_tokens)   = %s" % (pin if pin is not None else "НЕ Е ОТЧЕТЕН"))
    if pin is not None and pin < 200:
        print("  ⚠️  МАЛКО токени за изображение. Ако моделът не е vision-capable,")
        print("      вижда само текста, не пикселите. Оценката е шум.")
    print("ИЗХОД (completion)     = %s | finish=%s | %ss"
          % (usage.get("completion_tokens"), finish, elapsed))

    if args.raw:
        print("---- СУРОВ ОТГОВОР ----")
        print(content[:4000])
        print("------------------------")

    terms = _extract_terms(content)
    if not terms:
        print("Извлечени термини: НИКОИ (грешен формат или image не се разчита).")
        return 1 if not content.strip() else 0

    # Ground truth load
    truth = {}
    if args.expect:
        try:
            truth = json.load(open(args.expect, encoding="utf-8"))
        except Exception as exc:  # noqa: BLE001
            print("ГРЕШКА: не мога да прочета --expect (%s)" % exc, file=sys.stderr)
            return 2

    print("\nИзвлечени термини (%d):" % len(terms))
    ok = diff = nulled = 0
    for t in terms:
        term = _norm(t.get("term"))
        exp = {_norm(k): v for k, v in truth.items()} if truth and _norm(
            next(iter(truth), "")) == term else None
        # ако truth е dict термин->полета:
        if args.expect and not exp and term in {_norm(k) for k in truth}:
            pass
        line = "  %-50s vol=%s grow=%s cap=%s cr=%s related=%d" % (
            (t.get("term") or "?")[:50],
            t.get("volume"), t.get("growth_pct"),
            bool(t.get("growth_capped")), t.get("creators"),
            len(t.get("related") or []))
        print(line)
        if args.expect:
            key = t.get("term")
            e = truth.get(key)
            if e is None and truth:
                # пробвай съвпадение по нормализиран термин
                for k, v in truth.items():
                    if _norm(k) == term:
                        e = v
                        break
            if not e:
                diff += 1
                print("      [НЯМА истина за този термин в --expect]")
                continue
            mism = []
            for field in ("volume", "growth_pct", "growth_capped", "creators"):
                ev, av = e.get(field), t.get(field)
                if not (ev is None or _norm(ev) == _norm(av)):
                    mism.append("%s: очаквано %r, извлечено %r" % (field, ev, av))
            if (e.get("related") or []) and _norm(e["related"]) != _norm(t.get("related")):
                mism.append("related")
            if mism:
                diff += 1
                print("      [DIFF] " + "; ".join(mism))
            else:
                ok += 1
                print("      [OK]")
        elif any(v is None for v in (t.get("volume"), t.get("growth_pct"),
                                     t.get("creators"))):
            nulled += 1

    if args.expect:
        print("\nРЕЗУЛТАТ: %d OK · %d DIFF" % (ok, diff))
    elif nulled:
        print("\nЗабележка: %d термин(а) с null поле — цифрите не се разчитат." % nulled)
    return 0


if __name__ == "__main__":
    sys.exit(main())
