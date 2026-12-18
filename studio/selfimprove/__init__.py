"""studio.selfimprove — самоусъвършенстване: ledger + σ + drift + покритие на правила → ≤3 кандидата."""
import json, pathlib

SCHEMA_VERSION = "si-1"
LEDGER_PATH = "studio/knowledge/self-improve/ledger.jsonl"
CALIB_DIR = "studio/knowledge/calibration/"
CYCLES_DIR = "studio/selfimprove/cycles/"


def status(root=None):
    """Агрегат за панел #si-panel: ledger tail + calibration + drift + coverage + candidates."""
    if root is None:
        root = pathlib.Path(__file__).resolve().parents[2]
    root = pathlib.Path(root)
    ledger = root / LEDGER_PATH
    calib_dir = root / CALIB_DIR
    cycles_dir = root / CYCLES_DIR

    # Ledger tail (последни ≤20 записа)
    ledger_tail = []
    if ledger.exists():
        with open(ledger, encoding="utf-8") as f:
            lines = f.readlines()
        for line in lines[-20:]:
            try:
                ledger_tail.append(json.loads(line))
            except json.JSONDecodeError:
                continue

    # Calibration (последен файл)
    calibration = None
    if calib_dir.exists():
        calib_files = sorted(calib_dir.glob("calib-*.json"))
        if calib_files:
            try:
                calibration = json.loads(calib_files[-1].read_text(encoding="utf-8"))
            except (json.JSONDecodeError, OSError):
                pass

    # Последен cycle файл
    drift = {}
    coverage = {}
    candidates = []
    cycle_ts = None
    if cycles_dir.exists():
        cycle_files = sorted(cycles_dir.glob("*.json"))
        if cycle_files:
            try:
                cyc = json.loads(cycle_files[-1].read_text(encoding="utf-8"))
                cycle_ts = cyc.get("stamp")
                candidates = cyc.get("candidates", [])[:3]
                c_drift = cyc.get("drift")
                if isinstance(c_drift, (int, float)):
                    drift = {"drift": c_drift, "items": cyc.get("drift_items", [])}
                elif isinstance(c_drift, dict):
                    drift = c_drift
                c_cov = cyc.get("coverage")
                if isinstance(c_cov, dict):
                    coverage = {"covered": c_cov.get("covered", 0), "total": c_cov.get("total", 0)}
                elif isinstance(c_cov, str) and "/" in c_cov:
                    cov_parts = c_cov.split("/", 1)
                    try:
                        coverage = {"covered": int(cov_parts[0] or 0), "total": int(cov_parts[1] or 0)}
                    except ValueError:
                        coverage = {"covered": 0, "total": 0}
            except (json.JSONDecodeError, OSError):
                pass

    return {"ok": True, "data": {
        "ledger_tail": ledger_tail,
        "calibration": calibration,
        "drift": drift,
        "coverage": coverage,
        "candidates": candidates,
        "cycle_ts": cycle_ts,
    }}
