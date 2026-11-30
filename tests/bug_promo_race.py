"""红测试丙（争用）：两路抢「结算升正全局互斥」，无锁则双成。

判定口径（互斥名：结算升正全局互斥；争用探针 duel_promo_lock_pack）：
- 全局互斥锁「持有—释放」两路并发只能一路进入（另一路被 409 挡在临界区外）；
- 结算 promote 临界区内的两路请求必须串行、败方零官方写；
- 修前 promote 不抢全局锁，临界区可同时进入 → 本测试红。
"""
from __future__ import annotations

import threading
import time

import locks
from promo_fixture import (
    audit_actions,
    fresh_db,
    promote_in_threads,
    race_gate,
    seed_two_locked,
    state_counts,
)

RESOURCE = "结算升正全局互斥"  # 互斥名


def test_duel_promo_lock_pack_excludes():
    """duel_promo_lock_pack：两路并发抢同一全局互斥，只允许一路持有。"""
    with fresh_db():
        barrier = threading.Barrier(2)
        results: dict[int, str] = {}

        def worker(i: int) -> None:
            c = locks.connect()
            try:
                barrier.wait(timeout=10)
                locks.acquire_global_lock(c, RESOURCE, f"duel-{i}", "duel_promo_lock_pack")
                results[i] = "acquired"
                time.sleep(0.25)  # 持锁窗口，逼另一路撞上
            except Exception as exc:  # noqa: BLE001
                results[i] = f"blocked:{type(exc).__name__}"
            finally:
                try:
                    locks.release_lock(c, RESOURCE, f"duel-{i}")
                    c.commit()
                except Exception:  # noqa: BLE001
                    pass
                c.close()

        ts = [threading.Thread(target=worker, args=(i,)) for i in range(2)]
        for t in ts:
            t.start()
        for t in ts:
            t.join(timeout=20)

        print("[丙-lock] duel results:", results)
        assert sorted(results.values()).count("acquired") == 1, (
            f"全局互斥应恰好一路持有，实际 {results}（升正全局互斥未串行）"
        )


def test_duel_promote_only_one_critical_section():
    with fresh_db():
        aid, bid, headers = seed_two_locked()
        with race_gate():
            results = promote_in_threads([aid, bid], headers)
        st = state_counts()
        acts = audit_actions()
        print("[丙-promote] results:", results)
        print("[丙-promote] rows:", st["rows"], "| audits:", acts)

        # 临界区只准入一次官方：串行第二笔升正只能整笔拒写或作用于非官方批次，
        # 绝不能出现两行 official；败方零官方 + 留痕。
        assert st["official_col"] == 1 and st["status_col"] == 1, (
            f"全局互斥后官方应唯一，实际 official={st['official_col']} status={st['status_col']}"
        )
        assert not st["inconsistent_ids"], f"两列不一致: {st['inconsistent_ids']}"
        # 成功 promote 审计恰 1 条；败方留痕（promote_rejected 或 supersede 之一）
        assert acts.count("promote") == 1, f"成功 promote 审计应 1 条，实际 {acts}"
        assert ("promote_rejected" in acts) or ("supersede" in acts), (
            f"败方未留痕（promote_rejected/supersede），审计: {acts}"
        )
