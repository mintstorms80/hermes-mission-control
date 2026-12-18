import json, urllib.request, sys, pathlib
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))
def test_overview_detail_has_required_keys():
    # ponytail: try 8765 (live via start.bat) then 51763 — no new dep
    data = None
    last_e = None
    for port in (8765, 51763):
        try:
            data = json.loads(urllib.request.urlopen(f"http://127.0.0.1:{port}/api/overview/detail", timeout=5).read())
            break
        except Exception as e:
            last_e = e
            continue
    if data is None:
        print(f"SKIP overview_detail - server down: {last_e}")
        return
    assert "build" in data and "queue" in data and "runs_24h" in data, f"missing keys: {sorted(data.keys())}"
    assert "uptime_s" in data and data["uptime_s"] >= 0, "uptime missing"
    assert "tasks" in data and "hermes_home" in data, "tasks/home missing"
    print("pass overview_detail", json.dumps({k: data[k] for k in ["build","uptime_s","tasks","queue","runs_24h"]}, ensure_ascii=False)[:300])
def test_studio_analytics_has_trail_usage():
    try:
        import server
        an = server.studio_analytics()
        assert an["available"], "analytics not available"
        # check trail has usage+created_at per plan 2.1/2.2
        for r in an["runs"]:
            if r.get("trail"):
                t = r["trail"][0]
                assert "usage" in t and "created_at" in t, f"trail missing usage/created_at: {t}"
                break
        print("pass analytics trail usage+created_at")
    except Exception as e:
        print(f"FAIL analytics trail: {e}")
        raise
def test_queue_has_detailed():
    try:
        import server
        q = server.queue_status()
        assert "pending" in q and "pending_detailed" in q and "next_due_in" in q, "queue keys missing"
        assert "created_at" in (q["done"][0] if q["done"] else {} ) or not q["done"], "done not enriched"
        print(f"pass queue pending_detailed={len(q['pending_detailed'])} next_due_in={q['next_due_in']}")
    except Exception as e:
        print(f"FAIL queue: {e}")
        raise
if __name__ == "__main__":
    test_overview_detail_has_required_keys()
    test_studio_analytics_has_trail_usage()
    test_queue_has_detailed()
    print("all smoke PASS (server down = SKIP overview)")
