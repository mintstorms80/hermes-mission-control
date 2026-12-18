"""Анализатор — прескриптивен слой над studio_analytics().

Read-only. Не променя runs.db, не прилага промени автоматично.
Пакетира данните по подобие на studio_analytics() в server.py; двигателят
с препоръки се добавя в следваща стъпка.

    python studio/analyst.py
"""
import json
import pathlib
import sys

HERE = pathlib.Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))  # за import на server.py

from server import studio_analytics  # noqa: E402  (path tweak преди import)


THRESHOLD = 4.2  # текущият праг според CLAUDE.md (от 11.08)


def recommend(data):
    """Детерминистични правила. Всяка препоръка = {kind, evidence, what, where}.

    kind ∈ {weakest_axis, top_veto, axis_concentration, pass_rate_trend,
            first_round_share, infrastructure_hunger, threshold_myth}
    """
    out = []
    if not data.get("available"):
        return out

    # 1 · Най-слабата ос (generated — описва модела, не ръчни чернови)
    ax = (data.get("axes_by_mode") or {}).get("generated") or []
    if ax:
        worst = ax[0]  # _axis_stats ги сортира worst-first
        out.append({
            "kind": "weakest_axis",
            "evidence": "ос '%s' avg=%.2f (n=%d, min=%.1f, max=%.1f)" % (
                worst["axis"], worst["avg"], worst["n"], worst["min"], worst["max"]),
            "what": "Повдигането е в методологията (SCRIPT-ENGINE Стъпка 9), не в прага.",
            "where": "studio/knowledge/SCRIPT-ENGINE-v1.md",
        })

    # 2 · Най-честото вето (също generated)
    blocks = (data.get("blocking_by_mode") or {}).get("generated") or []
    for b in blocks[:2]:
        out.append({
            "kind": "top_veto",
            "evidence": "вeto '%s' — %d пъти" % (b["axis"], b["count"]),
            "what": "Правилото е написано в проза → не се спазва. Направи го видима принуда "
                    "(gate, като 🚦 ГЕЙТ 2.5).",
            "where": "studio/loop.py → structure_scan()",
        })

    # 2b · Концентрация на ветотата — ако едно вето държи >80% от всички
    # блокирания в generated, проблемът НЕ е „разляно качество", а един
    # конкретен формат/правило. По-тясна препоръка от top_veto.
    if blocks:
        total_blocks = sum(b["count"] for b in blocks)
        if total_blocks > 0:
            top = blocks[0]
            share = top["count"] / total_blocks
            if share > 0.8:
                out.append({
                    "kind": "axis_concentration",
                    "evidence": "вeto '%s' държи %d%% от всички блокирания (%d/%d в generated)" % (
                        top["axis"], int(share * 100), top["count"], total_blocks),
                    "what": "Не разляно качество — един формат/правило. Поправи конкретното, "
                            "останалите ветота ще изчезнат от само себе си.",
                    "where": "studio/loop.py → structure_scan()",
                })

    # 3 · Pass-rate тренд (последните 30 валидни срещу предишните) — хваща
    # регресии след внос на методология. Изисква n≥10 от двете страни, иначе
    # шум.
    valid_runs = [r for r in (data.get("runs") or []) if r.get("valid")]
    if len(valid_runs) >= 20:
        recent = valid_runs[-30:]
        prior = valid_runs[:-30] if len(valid_runs) > 30 else []
        def _pr(rows):
            n = len(rows)
            p = sum(1 for r in rows if r.get("status") == "passed")
            return (p / n * 100) if n else 0.0, p, n
        pr_recent, p_r, n_r = _pr(recent)
        pr_prior, p_p, n_p = _pr(prior)
        delta = pr_recent - pr_prior
        if abs(delta) >= 10:
            direction = "надолу" if delta < 0 else "нагоре"
            out.append({
                "kind": "pass_rate_trend",
                "evidence": "последни %d прогона: pass_rate %.1f%% (%d/%d) срещу предишни %d: %.1f%% (%d/%d); Δ=%+.1f%%" % (
                    n_r, pr_recent, p_r, n_r, n_p, pr_prior, p_p, n_p, delta),
                "what": ("Тренд %s. Ако е регресия — сравни последния внос на методология "
                         "с LOCAL-DELTAS.md датите. Ако е напредък — какво се е променило?" % direction),
                "where": "studio/knowledge/LOCAL-DELTAS.md",
            })

    # 3b · First-round share — ако делът на passed на първи рунд пада под 0.7,
    # max_rounds=3 не помага: писателят не успява от първия път, но кръг 2
    # рядко подобрява нещо. Съществуващите first_round_passes / passed ги
    # прави евтино.
    gen_totals = ((data.get("totals_by_mode") or {}).get("generated") or {})
    p = gen_totals.get("passed") or 0
    fr = gen_totals.get("first_round_passes") or 0
    if p >= 5:
        share = fr / p
        if share < 0.7:
            out.append({
                "kind": "first_round_share",
                "evidence": "first_round_passes=%d / passed=%d = %.0f%% (под 70%%)" % (
                    fr, p, share * 100),
                "what": "max_rounds=3 не помага — писателят не улучва в кръг 2. "
                        "Проблемът е в качеството на първия изход, не в броя рундове.",
                "where": "studio/loop.py → MAX_ROUNDS",
            })

    # 4 · Инфраструктурен глад — ако невалидните/buckets доминират, проблемът е
    # транспортен, НЕ методологичен. Не пипай осите.
    bk = data.get("buckets") or {}
    total_runs = sum(bk.values()) or 1
    infra = (bk.get("no_iterations", 0) + bk.get("abandoned", 0)
             + bk.get("unmeasured", 0))
    if infra / total_runs > 0.5:
        out.append({
            "kind": "infrastructure_hunger",
            "evidence": "%d от %d прогона (%d%%) не стигат до оценка" % (
                infra, total_runs, int(infra / total_runs * 100)),
            "what": "Анализът на осите е шум при такъв дял. Първо хардуер/транспорт, "
                    "после методология.",
            "where": "studio/loop.py + transport (router logs)",
        })

    # 5 · Прагът — ако avg < threshold с марж >0.5, проблемът е в осите под прага,
    # не в самия праг. Числото от данните, не от памет.
    valid_total = (data.get("totals") or {}).get("valid") or {}
    avg = valid_total.get("avg_score")
    if avg is not None and (THRESHOLD - avg) > 0.5:
        out.append({
            "kind": "threshold_myth",
            "evidence": "avg=%.2f при threshold=%.2f (дельта %.2f)" % (
                avg, THRESHOLD, THRESHOLD - avg),
            "what": "Не сваляй прага — проблемът е в осите под него. Виж weakest_axis.",
            "where": "CLAUDE.md → ТВЪРДИ ПРАВИЛА (12.08)",
        })

    return out


def analyze():
    """Връща dict с данните + ключ 'recommendations'."""
    data = studio_analytics()
    data["recommendations"] = recommend(data)
    return data


if __name__ == "__main__":
    print(json.dumps(analyze(), ensure_ascii=False, indent=2))