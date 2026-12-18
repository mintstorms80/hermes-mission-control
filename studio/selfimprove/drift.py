"""drift.py — детектор на разминаване между трите източника на конфигурационна истина."""
import hashlib, json, pathlib, re, sys

ROOT = pathlib.Path(__file__).resolve().parents[2]
MODEL_CONFIG = ROOT / "studio/model-config.json"
AGENTS_JSON = ROOT / "studio/agents.json"
CLAUDE_MD = ROOT / "CLAUDE.md"

def _sha256(path):
    if not path.exists():
        return None
    return hashlib.sha256(path.read_bytes()).hexdigest()

def _load_model_config():
    if not MODEL_CONFIG.exists():
        return {}
    try:
        return json.loads(MODEL_CONFIG.read_text(encoding="utf-8"))
    except json.JSONDecodeError:
        return {}

def _load_agents():
    if not AGENTS_JSON.exists():
        return {}
    try:
        return json.loads(AGENTS_JSON.read_text(encoding="utf-8"))
    except json.JSONDecodeError:
        return {}

def _extract_claude_canon():
    """Извлича обявения канон от CLAUDE.md (writer/critic/provider)."""
    if not CLAUDE_MD.exists():
        return {}
    text = CLAUDE_MD.read_text(encoding="utf-8")
    canon = {}
    # Търси двойки вида writer X + critic Y
    m = re.search(r'writer[`\s]+([^\s`+,]+).*?critic[`\s]+([^\s`+,]+)', text, re.DOTALL)
    if m:
        canon["writer"] = m.group(1)
        canon["critic"] = m.group(2)
    # Търси provider — САМО в каноничния контекст.
    # 2026-10-20 (родител): regex-ът търсеше първото срещане в ЦЕЛИЯ файл.
    # Достатъчно беше едно историческо споменаване (напр. в ДОПЪЛНЕНИЕ) да
    # превърне канона в opencode-go -> лъжен DRIFT=1. Scope-ът е стеснен до
    # реда, който ДЕКЛАРИРА канона (съдържа writer+critic или model-config.json).
    scope = ""
    for _line in text.split("\n"):
        _l = _line.lower()
        if ("model-config.json" in _l) or ("writer" in _l and "critic" in _l):
            scope += _line + "\n"
    if not scope:
        scope = text
    m2 = re.search(r'(opencode-go|openrouter|anthropic)', scope)
    if m2:
        canon["provider"] = m2.group(1)
    return canon

def compute_drift():
    """Сравнява източниците и връща списък от разминавания.

    items: list от dict {"source", "expected", "actual"} — по едно за всяко
           разминаване между източниците (празен списък, ако всички съвпадат).
    hashes: sha256[:16] на ВСЕКИ сравняван източник (model-config, agents.json,
           rubrics.json, CLAUDE.md) — пълно покритие, не само избраните.

    Сравнява и provider-а: model-config.json vs agents.json (1b) и
    model-config.json vs CLAUDE.md канон (2). Разминаване = drift item.
    """
    items = []
    mc = _load_model_config()
    ag = _load_agents()
    canon = _extract_claude_canon()

    # 1. model-config.json vs agents.json
    mc_writer = mc.get("writer", "")
    mc_critic = mc.get("critic", "")
    mc_provider = mc.get("provider", "")

    ag_scribe = ""
    ag_critic = ""
    for role, info in ag.items():
        if isinstance(info, dict):
            if role == "scribe":
                ag_scribe = info.get("model", "")
            elif role == "critic":
                ag_critic = info.get("model", "")

    if mc_writer and ag_scribe and mc_writer != ag_scribe:
        items.append({"key": "writer", "source": "studio/agents.json",
                      "expected": mc_writer, "actual": ag_scribe,
                      "model_config": mc_writer, "agents_json": ag_scribe})
    if mc_critic and ag_critic and mc_critic != ag_critic:
        items.append({"key": "critic", "source": "studio/agents.json",
                      "expected": mc_critic, "actual": ag_critic,
                      "model_config": mc_critic, "agents_json": ag_critic})

    # 1b. provider: model-config.json vs agents.json
    # 2026-10-20 (родител): provider-ът на agents.json НЕ се сравняваше с model-config.json.
    # Измерено: agents.json сочеше opencode-go, model-config.json — openrouter, а
    # opencode-go връща HTTP 403 (Cloudflare 1010) / 429 (GoUsageLimitExceeded), т.е.
    # dashboard-ският agent runner беше мъртъв, докато studio loop-ът работеше.
    # Сравнението е case-insensitive, защото provider id-тата се пишат в различен регистър.
    # 2026-12-13 (Автор, D-07): ДВА провайдъра по договор — писателят (scribe)
    # върви на writer_provider, всички останали агенти и критикът — на provider.
    # Затова проверката е ПО РОЛЯ, вместо "всички в едно множество": scribe се
    # сравнява с writer_provider, останалите с provider. Не е разхлабване —
    # pin-ва роля; "всички равни на едно" вече не изразява договора.
    mc_prov_l = (mc_provider or "").strip().lower()
    mc_writer_prov_l = (mc.get("writer_provider") or "").strip().lower()
    offenders = []
    offender_roles = []
    for _role, _info in ag.items():
        # '_'-prefixed ключовете са МЕТАДАННИ, не агенти (виж agent_runner: тези
        # ключове се пропускат при изброяване на агентите).
        if _role.startswith("_"):
            continue
        if not isinstance(_info, dict):
            continue
        _p = (_info.get("provider") or "").strip().lower()
        if not _p:
            continue
        _expected = (mc_writer_prov_l or mc_prov_l) if _role == "scribe" else mc_prov_l
        if _expected and _p != _expected:
            offenders.append(_p)
            offender_roles.append("%s=%s (очаквано %s)" % (_role, _p, _expected))
    if offender_roles:
        items.append({"key": "provider", "source": "studio/agents.json",
                      "expected": mc_provider,
                      "actual": "/".join(sorted(set(offenders))),
                      "model_config": mc_provider,
                      "agents_json": "/".join(sorted(set(offenders))),
                      "offending_providers": sorted(set(offenders)),
                      "offending_roles": offender_roles})

    # 2. model-config.json vs CLAUDE.md канон
    if canon.get("writer") and mc_writer and canon["writer"] != mc_writer:
        items.append({"key": "writer", "source": "CLAUDE.md",
                      "expected": canon["writer"], "actual": mc_writer,
                      "model_config": mc_writer, "claude_md": canon["writer"]})
    if canon.get("critic") and mc_critic and canon["critic"] != mc_critic:
        items.append({"key": "critic", "source": "CLAUDE.md",
                      "expected": canon["critic"], "actual": mc_critic,
                      "model_config": mc_critic, "claude_md": canon["critic"]})
    if canon.get("provider") and mc_provider and canon["provider"] != mc_provider:
        items.append({"key": "provider", "source": "CLAUDE.md",
                      "expected": canon["provider"], "actual": mc_provider,
                      "model_config": mc_provider, "claude_md": canon["provider"]})

    # 3. agents.json vs CLAUDE.md канон
    if canon.get("writer") and ag_scribe and canon["writer"] != ag_scribe:
        items.append({"key": "writer", "source": "CLAUDE.md",
                      "expected": canon["writer"], "actual": ag_scribe,
                      "agents_json": ag_scribe, "claude_md": canon["writer"]})
    if canon.get("critic") and ag_critic and canon["critic"] != ag_critic:
        items.append({"key": "critic", "source": "CLAUDE.md",
                      "expected": canon["critic"], "actual": ag_critic,
                      "agents_json": ag_critic, "claude_md": canon["critic"]})

    # 4. sha256 на ВСЕКИ сравняван източник (включително CLAUDE.md и rubrics.json)
    watched = ["studio/model-config.json", "studio/agents.json", "studio/rubrics.json", "CLAUDE.md"]
    hashes = {}
    for rel in watched:
        h = _sha256(ROOT / rel)
        if h:
            hashes[rel] = h[:16]

    return {"drift": len(items), "items": items, "hashes": hashes}

def main():
    args = sys.argv[1:]
    result = compute_drift()
    if "--json" in args:
        print(json.dumps(result, ensure_ascii=False))
        return 0
    if "--gate" in args:
        if result["drift"] > 0:
            print("DRIFT FAIL: %d" % result["drift"])
            for item in result["items"]:
                print("  %s: %s vs %s" % (item["key"], item.get("model_config", item.get("agents_json", "")), item.get("claude_md", "")))
            return 1
        print("DRIFT OK: 0")
        return 0
    print("DRIFT items=%d ok=%d" % (result["drift"], 1 if result["drift"] == 0 else 0))
    for item in result["items"]:
        print("  %s: %s vs %s" % (item["key"], item.get("model_config", item.get("agents_json", "")), item.get("claude_md", "")))
    return 0

if __name__ == "__main__":
    sys.exit(main())
