"""红测试乙（总览假绿）：把「双官方」当成结算齐套 —— 总览跨表联查必须识破。

判定口径：
- 并发双升正后，总览 summary 的 official_status_count（status 列）须与
  official_settle_batches（official 列）一致，settle_official_consistent 为 True；
- 修前总览只数 official 列（=1），把 status 列双 official 掩盖成「齐套」→ 假绿 → 本测试红。
"""
from __future__ import annotations

from fastapi.testclient import TestClient

from app import app
from promo_fixture import fresh_db, promote_in_threads, seed_two_locked, state_counts


def _summary(headers) -> dict:
    c = TestClient(app)
    r = c.get("/api/dashboard/summary", headers=headers)
    assert r.status_code == 200, r.text
    return r.json()


def test_zonglan_not_duped_by_double_official():
    with fresh_db():
        aid, bid, headers = seed_two_locked()
        results = promote_in_threads([aid, bid], headers)
        st = state_counts()
        print("[乙] promote 结果:", results)
        print("[乙] rows:", st["rows"])

        s = _summary(headers)
        print("[乙] summary official 字段:", {
            k: s.get(k) for k in (
                "official_settle_batches", "official_status_count", "settle_official_consistent"
            )
        })

        # 总览口径必须与库内跨表一致
        assert "official_status_count" in s, "总览缺跨表字段 official_status_count"
        assert s["official_status_count"] == st["status_col"], (
            f"总览 status 计数 {s['official_status_count']} != 库内 {st['status_col']}"
        )
        assert s["official_settle_batches"] == st["official_col"], (
            f"总览 official 计数 {s['official_settle_batches']} != 库内 {st['official_col']}"
        )

        # 修前：status 列出现 2 行 official，但总览 still 报一块 → 一致应为 False
        assert s["official_status_count"] == 1, (
            f"status='official' 应恰 1 行，实际 {s['official_status_count']}（总览正把双官方当齐套）"
        )
        assert s["settle_official_consistent"] is True, (
            "总览未识破 official/status 双列不一致（结算齐套假绿）"
        )
