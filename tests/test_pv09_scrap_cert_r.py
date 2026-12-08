# -*- coding: utf-8 -*-
"""争用失败测：同报废组件双点签。

并发门闩：同组件两侧并发点签至多一笔；报废档双签皆拒、证号零增、台账双拒。
"""
from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor

import pytest


def _cert_count(db, batch_no):
    with db.connect() as conn:
        return conn.execute(
            "SELECT COUNT(*) AS c FROM lamin_cert WHERE batch_no=?", (batch_no,)
        ).fetchone()["c"]


def _next_cert_no(db):
    with db.connect() as conn:
        return conn.execute(
            "SELECT next_no AS n FROM cert_counter WHERE id=1"
        ).fetchone()["n"]


def _ledger(db, batch_no):
    with db.connect() as conn:
        rows = conn.execute(
            "SELECT * FROM cert_ledger WHERE batch_no=? ORDER BY id", (batch_no,)
        ).fetchall()
    return [dict(r) for r in rows]


def _double_sign(batch_no):
    from services import certs_svc

    def _one():
        try:
            certs_svc.sign_cert({"batch_no": batch_no, "power_w": 550.0}, "side-a")
            return "ok"
        except ValueError:
            return "rejected"

    with ThreadPoolExecutor(max_workers=2) as ex:
        return list(ex.map(lambda _: _one(), range(2)))


def test_r1_scrap_double_sign_both_rejected(fresh_db, scrap_fixture):
    """同报废组件双点签：两路皆拒，主边零写，证号零增，台账双拒。"""
    before = _next_cert_no(fresh_db)
    res = _double_sign("BATC-SCRAP-8")
    assert res == ["rejected", "rejected"]
    assert _cert_count(fresh_db, "BATC-SCRAP-8") == 0
    assert _next_cert_no(fresh_db) == before
    rows = _ledger(fresh_db, "BATC-SCRAP-8")
    assert len(rows) == 2 and all(r["decision"] == "拒签" for r in rows)


def test_r2_pass_double_sign_at_most_one(fresh_db, scrap_fixture):
    """同组件两侧并发点签至多一笔。"""
    before = _next_cert_no(fresh_db)
    res = _double_sign("BATC-PASS-1")
    assert res.count("ok") == 1 and res.count("rejected") == 1
    assert _cert_count(fresh_db, "BATC-PASS-1") == 1
    assert _next_cert_no(fresh_db) == before + 1
    rows = _ledger(fresh_db, "BATC-PASS-1")
    issued = [r for r in rows if r["decision"] == "签发"]
    assert len(issued) == 1
