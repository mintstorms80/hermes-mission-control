"""Pure analytics over normalized run rows; no DB or model calls.

2026-09-29 (MOD-002 CP-004): summarize() gained additive keys
`failure_taxonomy` {router_error, timeout, veto, other} and
`latency_p95_by_model`; every pre-existing key is untouched.
"""
import math
import statistics

TERMINAL = {'passed', 'failed', 'error', 'timeout', 'router_error', 'abandoned'}
COHORT_FIELDS = ('domain', 'mode', 'render_target', 'writer_model', 'critic_model',
                 'threshold', 'rubric_hash', 'methodology_hash')


def finite_number(value):
    if value is None or isinstance(value, bool):
        return None
    try:
        n = float(value)
    except (ValueError, TypeError, OverflowError):
        return None
    return n if math.isfinite(n) else None


def target_from_topic(topic, domain='video'):
    if domain != 'video':
        return None
    return 'h3' if 'minimax h3' in (topic or '').lower() else 'veo'


def cohort_key(row):
    return tuple(row.get(k) for k in COHORT_FIELDS)


def quality_row(row):
    score = finite_number(row.get('score'))
    critic = finite_number(row.get('critic_tokens'))
    writer = finite_number(row.get('writer_tokens'))
    return (str(row.get('status', '')).lower() in {'passed', 'failed'}
            and row.get('valid') is True and row.get('reason') == 'ok'
            and score is not None and 0 <= score <= 10
            and critic is not None and critic > 0
            and (row.get('mode') == 'draft'
                 or (row.get('mode') == 'generated'
                     and writer is not None and writer > 0)))


def _latency_s(row):
    """Role latency from created_at->finished_at in whole seconds; None if unmeasured."""
    try:
        import datetime as _dt
        a = _dt.datetime.fromisoformat(str(row.get('created_at')))
        b = _dt.datetime.fromisoformat(str(row.get('finished_at')))
        delta = (b - a).total_seconds()
    except (ValueError, TypeError):
        return None
    return delta if delta >= 0 else None


def _p95_nearest_rank(sorted_values):
    """p95 nearest-rank: index ceil(.95*n)-1; empty -> None."""
    if not sorted_values:
        return None
    n = len(sorted_values)
    return sorted_values[max(0, math.ceil(0.95 * n) - 1)]


def _usage_of(row):
    """Usage dict for a run row, under either key.

    2026-09-21: server.py rows carry `usage`; only older/test rows carried
    `_usage`. Reading `_usage` alone made role_metrics report zero coverage for
    every real run - a missing key read as "no data" is fine, but it looked
    like a measured zero in the dashboard.
    """
    for key in ('_usage', 'usage'):
        u = row.get(key)
        if isinstance(u, dict):
            return u
    return None


def role_metrics(rows):
    """Plan 1.4: per-role token/latency stats over run rows.

    Missing timing -> None (never 0); latency coverage_n counts measured rows.
    Token sums include every measured attempt; rows without usage are counted
    separately as unmeasured_attempts (missing is not zero).
    """
    all_rows = list(rows)
    rows = [r for r in all_rows if _usage_of(r) is not None]
    roles = {}
    for role in ('writer', 'critic'):
        measured = [r for r in rows if isinstance(_usage_of(r).get(role), dict)]
        lats = sorted(v for v in (_latency_s(r) for r in measured) if v is not None)
        modes = {m: sum(1 for r in measured if r.get('mode') == m)
                 for m in ('generated', 'draft') if any(r.get('mode') == m for r in measured)}
        notes = ['small_sample'] if 0 < len(lats) < 20 else []
        roles[role] = {
            'token_in_total': sum(int(_usage_of(r)[role].get('prompt_tokens') or 0)
                                  for r in measured
                                  if finite_number(_usage_of(r)[role].get('prompt_tokens')) is not None),
            'token_out_total': sum(int(_usage_of(r)[role].get('completion_tokens') or 0)
                                   for r in measured
                                   if finite_number(_usage_of(r)[role].get('completion_tokens')) is not None),
            'coverage_n': len(measured),
            'latency_coverage_n': len(lats),
            'latency_median_s': statistics.median(lats) if lats else None,
            'latency_p95_s': _p95_nearest_rank(lats),
            'modes': modes, 'notes': notes,
        }
    # Брои се върху ВСИЧКИ входни редове, не върху прецедените: ред без usage
    # изобщо не стигаше до тук и не се броеше като неизмерен (2026-09-21).
    unmeasured = sum(1 for r in all_rows
                     if not any(isinstance((_usage_of(r) or {}).get(k), dict)
                                and (_usage_of(r) or {})[k]
                                for k in ('writer', 'critic')))
    return {'writer': roles['writer'], 'critic': roles['critic'],
            'unmeasured_attempts': unmeasured}


def _failure_taxonomy(rows):
    """Why terminal runs did not pass, as four named buckets (MOD-002 CP-004).

    Counted over TERMINAL rows only, so the invariant
        sum(failure_taxonomy.values()) == terminal_n - operational_pass_n
    holds. `veto` = non-passed with at least one blocking issue recorded (the
    regex/structure/veo gate refused it); `router_error` and `timeout` are
    their own transport classes; everything else non-passed (error, abandoned,
    failed without blockers) lands in `other`.
    """
    tax = {'router_error': 0, 'timeout': 0, 'veto': 0, 'other': 0}
    for r in rows:
        status = str(r.get('status', '')).lower()
        if status not in TERMINAL or status == 'passed':
            continue
        if status == 'router_error':
            tax['router_error'] += 1
        elif status == 'timeout':
            tax['timeout'] += 1
        elif r.get('blocking'):
            tax['veto'] += 1
        else:
            tax['other'] += 1
    return tax


def _latency_p95_by_model(rows):
    """Per-writer-model p95 wall latency (nearest-rank), measured rows only.

    A model with no measurable run is absent from the dict entirely (missing
    is not zero - the repo-wide convention). Rows without writer_model are
    bucketed under '(unknown)'.
    """
    by_model = {}
    for r in rows:
        lat = _latency_s(r)
        if lat is None:
            continue
        model = str(r.get('writer_model') or '(unknown)')
        by_model.setdefault(model, []).append(lat)
    return {m: _p95_nearest_rank(sorted(v)) for m, v in sorted(by_model.items())}


def summarize(rows):
    rows = list(rows)
    terminal = [r for r in rows if str(r.get('status', '')).lower() in TERMINAL]
    quality = [r for r in rows if quality_row(r)]
    scores = [finite_number(r['score']) for r in quality]
    passed = lambda rs: sum(str(r.get('status', '')).lower() == 'passed' for r in rs)
    rate = lambda n, d: round(100 * n / d, 2) if d else None
    return dict(total_n=len(rows), terminal_n=len(terminal), quality_n=len(quality),
                operational_pass_n=passed(terminal), quality_pass_n=passed(quality),
                operational_pass_rate=rate(passed(terminal), len(terminal)),
                quality_pass_rate=rate(passed(quality), len(quality)),
                mean_score=round(statistics.mean(scores), 3) if scores else None,
                median_score=statistics.median(scores) if scores else None,
                score_sd=statistics.stdev(scores) if len(scores) >= 2 else None,
                failure_taxonomy=_failure_taxonomy(terminal),
                latency_p95_by_model=_latency_p95_by_model(rows))
