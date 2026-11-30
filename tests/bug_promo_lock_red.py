"""红测试甲（甲口径）：双会话同时升正两个 locked 批次 —— 败方整笔拒写、正式官方零增。

判定口径（甲）：
- 全局「结算升正全局互斥」必须让两路串行；
- 败方 promote 整笔拒写（4xx），绝不允许两行同时 official=1 / status=official；
- 胜方官方 +1、旧官方 -1，净官方增量为 0。

修前（BUGFIX-15 埋雷）预期：两路都 200，出现两行 status='official' + 一行 official=0 的不一致 = 假绿 → 本测试红。
"""
from __future__ import annotations

from promo_fixture import (
    fresh_db,
    promote_in_threads,
    race_gate,
    seed_two_locked,
    state_counts,
)


def _print_state(st: dict) -> None:
    print("  rows:", st["rows"])
    print("  official_col =", st["official_col"],
          "| status_col =", st["status_col"],
          "| inconsistent =", st["inconsistent_ids"])


def test_jia_one_official_and_loser_rejected():
    with fresh_db():
        aid, bid, headers = seed_two_locked()
        with race_gate():  # 逼出并发交错：修前两路都穿降版栅栏 → 双成；修后仅一路 →
            results = promote_in_threads([aid, bid], headers)
        st = state_counts()
        print("[甲] promote 结果:", results)
        _print_state(st)

        # 1) 双升正串行化：绝无「双静默成」——official 列、status 列都只 1 行，
        #    两列一致；串行到达的第二笔升正只能整笔拒写或作用于非官方批次，
        #    其目标批次最终不得为 official（败方零官方）。
        assert st["official_col"] == 1, f"official=1 行数应为 1，实际 {st['official_col']}（双升正）"
        assert st["status_col"] == 1, f"status='official' 行数应为 1，实际 {st['status_col']}（双升正）"
        assert not st["inconsistent_ids"], f"official/status 两列不一致批次: {st['inconsistent_ids']}"
        # 恰一路最终持有官方；另一路（若 200）目标批次必为非官方（其写入被判拒/降级）
        winners = [r for r in st["rows"] if r["official"] == 1]
        assert len(winners) == 1, f"官方赢家应唯一: {winners}"
        lose_bid = bid if winners[0]["id"] == aid else aid
        lose_row = next(r for r in st["rows"] if r["id"] == lose_bid)
        assert lose_row["official"] == 0 and lose_row["status"] != "official", (
            f"败方批次 {lose_bid} 仍持官方: {lose_row}（双升正未拒写）"
        )


def test_jia_net_official_gain_zero():
    with fresh_db():
        aid, bid, headers = seed_two_locked()
        before = state_counts()["official_col"]
        with race_gate():
            results = promote_in_threads([aid, bid], headers)
        st = state_counts()
        print("[甲-净增] before =", before, "after =", st["official_col"], "results =", results)
        _print_state(st)

        # 旧官方降版、胜方升正：官方总数不变（净增 0），且仍唯一
        assert st["official_col"] == before == 1, (
            f"官方净增应 0 且恒为 1，before={before} after={st['official_col']}"
        )
        assert st["status_col"] == 1 and not st["inconsistent_ids"]
