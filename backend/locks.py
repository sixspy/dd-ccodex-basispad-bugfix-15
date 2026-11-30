"""写路径资源锁。

含两类互斥：
- 单资源锁 ``settle:{bid}`` / ``funding:{sid}`` 等（``acquire_lock``，按 resource 独占）；
- 全局互斥 ``结算升正全局互斥``（``acquire_global_lock``），跨批次串行所有升正写区，
  保证任何时刻最多一个 official（双升正落败方整笔拒写）。

``acquire_global_lock`` 用 UNIQUE 约束做原子 test-and-set：抢锁行 INSERT 之后立即提交，
竞争方下一次 INSERT 命中 UNIQUE 立刻 409，不会出现「读无锁—都写—双成」的假绿。
"""
from __future__ import annotations

import secrets
import sqlite3
import time

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel

from auth import current_user
from db import connect

router = APIRouter(prefix="/api/locks", tags=["locks"])

# 结算升正全局互斥：跨批次、跨会话串行所有 promote 写区（败方零官方写）
SETTLE_PROMOTE_RESOURCE = "结算升正全局互斥"


class LockBody(BaseModel):
    resource: str
    reason: str = ""
    ttl_sec: int = 120


def acquire_lock(conn, resource: str, holder: str, reason: str = "", ttl_sec: int = 120) -> None:
    now = time.time()
    conn.execute("DELETE FROM write_locks WHERE expires_at < ?", (now,))
    row = conn.execute("SELECT * FROM write_locks WHERE resource=?", (resource,)).fetchone()
    if row and row["holder"] != holder and row["expires_at"] > now:
        raise HTTPException(409, f"资源锁定中: {resource} by {row['holder']}")
    conn.execute("DELETE FROM write_locks WHERE resource=?", (resource,))
    conn.execute(
        "INSERT INTO write_locks(resource,holder,reason,expires_at) VALUES(?,?,?,?)",
        (resource, holder, reason, now + ttl_sec),
    )


def _try_acquire_global(conn, resource: str, holder: str, reason: str, ttl_sec: int):
    """原子 test-and-set 一次；成功返回本路 holder，撞锁返回 (占用者, 到期时间)。"""
    now = time.time()
    conn.execute("DELETE FROM write_locks WHERE resource=? AND expires_at < ?", (resource, now))
    try:
        conn.execute(
            "INSERT INTO write_locks(resource,holder,reason,expires_at) VALUES(?,?,?,?)",
            (resource, holder, reason, now + ttl_sec),
        )
        conn.commit()  # 立即提交，让竞争方下次 INSERT 命中 UNIQUE
        return holder
    except sqlite3.IntegrityError:
        conn.rollback()
        row = conn.execute(
            "SELECT holder,expires_at FROM write_locks WHERE resource=?", (resource,)
        ).fetchone()
        if row:
            return row["holder"], row["expires_at"]
        return "?", now


def acquire_global_lock(conn, resource: str, holder: str, reason: str = "", ttl_sec: int = 120,
                        wait_sec: float = 0.0) -> str:
    """抢全局互斥（结算升正全局互斥），返回本路唯一 holder token。

    默认单次原子 test-and-set：抢锁行 INSERT 后立即提交；若该资源已被他人持有则
    INSERT 命中 UNIQUE，立即抛 HTTPException(409)，调用方据此「败方整笔拒写」。
    只有完全串行（前一路已释放）时后一路才拿得到，从而既不双成也不误伤顺序升正。
    释放必须使用返回的 token（不可用用户名，避免败方误删胜方持有的锁）。
    """
    holder_tag = f"{holder}:{secrets.token_hex(6)}"
    deadline = time.time() + wait_sec
    while True:
        held = _try_acquire_global(conn, resource, holder_tag, reason, ttl_sec)
        if held == holder_tag:
            return holder_tag
        other, expires = held
        if time.time() >= deadline:
            raise HTTPException(
                409,
                f"全局互斥争用未果: {resource} 占用者 {other} 至 {expires:.0f}；本路整笔拒写",
            )
        time.sleep(0.01)


def release_global_lock(conn, resource: str, holder_tag: str) -> None:
    """仅释放本路 token 持有的全局锁；token 不匹配则不动（防误删胜方锁）。"""
    conn.execute(
        "DELETE FROM write_locks WHERE resource=? AND holder=?", (resource, holder_tag)
    )


def release_lock(conn, resource: str, holder: str) -> None:
    """释放单资源锁（settle:{bid} / funding:{sid} 等，holder 即用户名）。"""
    conn.execute("DELETE FROM write_locks WHERE resource=? AND holder=?", (resource, holder))


@router.get("")
def list_locks(user=Depends(current_user)):
    with connect() as conn:
        rows = conn.execute("SELECT * FROM write_locks ORDER BY id DESC").fetchall()
        return [dict(r) for r in rows]


@router.post("/acquire")
def api_acquire(body: LockBody, user=Depends(current_user)):
    with connect() as conn:
        acquire_lock(conn, body.resource, user["username"], body.reason, body.ttl_sec)
        conn.commit()
    return {"ok": True, "resource": body.resource, "holder": user["username"]}


@router.post("/release")
def api_release(body: LockBody, user=Depends(current_user)):
    with connect() as conn:
        release_lock(conn, body.resource, user["username"])
        conn.commit()
    return {"ok": True}
