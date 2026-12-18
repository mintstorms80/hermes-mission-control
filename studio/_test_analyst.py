"""Smoke тестове за analyst.py — детерминистичните правила, без истинската БД.

analyst.py вече не чете runs.db директно (стовърът е server.studio_analytics()),
затова тестовете тук упражняват recommend() върху синтетични данни и правят
един read-only smoke над реалния analyze().
"""
import sys, pathlib, json

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
import analyst


def test_missing_analytics():
    recs = analyst.recommend({"available": False})
    assert recs == []
    print("missing_analytics: OK")


def test_weakest_axis():
    data = {"available": True,
            "axes_by_mode": {"generated": [{"axis": "veo_feasible", "avg": 2.1,
                                            "n": 5, "min": 1.0, "max": 3.0}]}}
    recs = analyst.recommend(data)
    assert recs and recs[0]["kind"] == "weakest_axis", recs
    print("weakest_axis: OK")


def test_infrastructure_hunger():
    data = {"available": True,
            "buckets": {"no_iterations": 90, "abandoned": 5, "unmeasured": 0,
                        "ok": 1}}
    recs = analyst.recommend(data)
    assert any(r["kind"] == "infrastructure_hunger" for r in recs), recs
    print("infrastructure_hunger: OK")


def test_real_analyze():
    d = analyst.analyze()
    assert d["available"] is True
    assert isinstance(d["recommendations"], list)
    print("real_analyze: OK - %d recommendations" % len(d["recommendations"]))


def main():
    test_missing_analytics()
    test_weakest_axis()
    test_infrastructure_hunger()
    test_real_analyze()
    print("\nVsichki testove minaha.")


if __name__ == "__main__":
    main()
