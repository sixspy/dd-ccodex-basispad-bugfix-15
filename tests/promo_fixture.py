"""双升正缺陷复现公共夹具（各红测试 import 用）。

只负责：临时库、登录头、造两个 locked 批次、并发双 promote。
不负责任何业务断言——三段红测试各自断言。

会话与数据流走真实 HTTP（TestClient → FastAPI → 服务层 → DB），
故全局锁服务、结算服务、审计、总览等真实代码路径都会被穿过。

DB 隔离：每个测试用 `fresh_db()` 切到独立临时库并在结束时还原，
绝不碰仓库里提交的 data/app.db 或 test_smoke 的 data/test_app.db。
"""
from __future__ import annotations

import os
import sys
import tempfile
import threading
import time
from contextlib import contextmanager
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT / "backend") not in sys.path:
    sys.path.insert(0, str(ROOT / "backend"))
os.environ.setdefault("BASISPAD_TEST", "1")

import db as dbmod  # noqa: E402

from fastapi.testclient import TestClient  # noqa: E402

from app import app  # noqa: E402

ADMIN = {"username": "admin", "password": "admin123"}


@contextmanager
def fresh_db():
    """切到独立临时库、初始化种子；退出时还原原 DB_PATH。"""
    orig = dbmod.DB_PATH
    tmp = Path(tempfile.mkdtemp(prefix="basispad_promo_")) / "app.db"
    dbmod.DB_PATH = tmp
    dbmod.init_db()
    try:
        yield tmp
    finally:
        dbmod.DB_PATH = orig


def _login() -> dict:
    c = TestClient(app)
    r = c.post("/api/auth/login", json=ADMIN)
    assert r.status_code == 200, r.text
    return {"Authorization": f"Bearer {r.json()['token']}"}


def seed_two_locked():
    """在 1 个既有官方 + 草稿的种子上，再造两个不同 locked 批次。返回 (aid, bid, headers)。"""
    with dbmod.connect() as conn:
        conn.execute("DELETE FROM settle_items WHERE batch_id>2")
        conn.execute("DELETE FROM settle_batches WHERE id>2")
        conn.execute("UPDATE settle_batches SET official=0, status='draft', locked_at=NULL WHERE id=2")
        conn.execute("UPDATE settle_batches SET official=1, status='official' WHERE id=1")
        conn.execute("DELETE FROM write_locks")
        now = time.time()
        ids = []
        for code, title in (("SET-9000", "双升正甲批"), ("SET-9001", "双升正乙批")):
            cur = conn.execute(
                "INSERT INTO settle_batches(code,title,status,official,version,funding_count,mtm_total,"
                "created_by,created_at,locked_at,note) VALUES(?,?,?,?,?,?,?,?,?,?,?)",
                (code, title, "locked", 0, 1, 0, 0, "admin", now, now, ""),
            )
            ids.append(cur.lastrowid)
        conn.commit()
    headers = _login()
    return ids[0], ids[1], headers


class _Gate:
    def __init__(self, n: int = 2, timeout: float = 0.6) -> None:
        self.n = n
        self.count = 0
        self.ev = threading.Event()
        self.timeout = timeout
        self.lk = threading.Lock()

    def arrive(self) -> None:
        with self.lk:
            self.count += 1
            if self.count >= self.n:
                self.ev.set()
        self.ev.wait(self.timeout)


class _GateConn:
    """把结算升正「旧官方降版」语句变成同步栅栏：

    并发两路都在这里抵达时立即放行（逼出并发交错 = 双官方 = 假绿）；
    若只有一路抵达（全局互斥已把另一路挡在 acquire），则超时放行（单官方）。

    修复前后同一夹具都能跑：修前两路都到 → 交错双成（红）；修后仅一路到 → 单成（绿）。
    """

    def __init__(self, real, gate: _Gate) -> None:
        self._real = real
        self._gate = gate

    def execute(self, sql, *args, **kwargs):
        cur = self._real.execute(sql, *args, **kwargs)
        if "official=0" in sql and "WHERE official=1" in sql:
            self._gate.arrive()
        return cur

    def __getattr__(self, name):
        return getattr(self._real, name)

    def __enter__(self):
        self._real.__enter__()
        return self

    def __exit__(self, *exc):
        return self._real.__exit__(*exc)

    def __iter__(self):
        return iter(self._real)


@contextmanager
def race_gate(n: int = 2, timeout: float = 0.6):
    """在 settle_svc.connect 上套同步栅栏，让并发双升正确定性交错/串行。"""
    import settle_svc

    real_connect = settle_svc.connect
    gate = _Gate(n, timeout)
    settle_svc.connect = lambda: _GateConn(real_connect(), gate)
    try:
        yield gate
    finally:
        settle_svc.connect = real_connect


def promote_in_threads(ids, headers):
    """并发（barrier 对齐）对两个批次各打一次 promote；返回每路 (status_code, body)。"""
    barrier = threading.Barrier(len(ids))
    results: dict[int, tuple[int, object]] = {}

    def worker(bid: int) -> None:
        c = TestClient(app)
        try:
            barrier.wait(timeout=10)
            r = c.post(f"/api/settle/batches/{bid}/promote", headers=headers)
            try:
                body = r.json()
            except Exception:  # noqa: BLE001
                body = {"raw": r.text}
            results[bid] = (r.status_code, body)
        except Exception as exc:  # noqa: BLE001
            results[bid] = (-1, repr(exc))

    threads = [threading.Thread(target=worker, args=(i,)) for i in ids]
    for t in threads:
        t.start()
    for t in threads:
        t.join(timeout=30)
    return results


def state_counts() -> dict:
    """跨表统计：official==1 计数、status=='official' 计数、两列不一致的批次 id。"""
    with dbmod.connect() as conn:
        official_col = conn.execute(
            "SELECT COUNT(*) c FROM settle_batches WHERE official=1"
        ).fetchone()["c"]
        status_col = conn.execute(
            "SELECT COUNT(*) c FROM settle_batches WHERE status='official'"
        ).fetchone()["c"]
        inconsistent = [
            r["id"]
            for r in conn.execute(
                "SELECT id FROM settle_batches WHERE (official=1 AND status!='official')"
                " OR (official=0 AND status='official')"
            ).fetchall()
        ]
        all_rows = [dict(r) for r in conn.execute(
            "SELECT id, code, status, official FROM settle_batches ORDER BY id"
        ).fetchall()]
    return {
        "official_col": official_col,
        "status_col": status_col,
        "inconsistent_ids": inconsistent,
        "rows": all_rows,
    }


def audit_actions() -> list[str]:
    with dbmod.connect() as conn:
        return [r["action"] for r in conn.execute(
            "SELECT action FROM audit_logs ORDER BY id DESC LIMIT 10"
        ).fetchall()]
