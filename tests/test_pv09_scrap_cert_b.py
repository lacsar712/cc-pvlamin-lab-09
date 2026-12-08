# -*- coding: utf-8 -*-
"""失败测乙：边框合并对账误标报废片可签假绿。

乙侧门闩：点签意图入旁路账册双写两轨影子出厂条，主签章席零改；
仅非报废 EL 集合可进外发读引用；报废条沉只读归档；
边框合并队列同锁报废形态；报废档与签章主边跨表联查账实同源。
"""
from __future__ import annotations

import pytest


def _cert_total(db):
    with db.connect() as conn:
        return conn.execute("SELECT COUNT(*) AS c FROM lamin_cert").fetchone()["c"]


def _shadow_rows(db, batch_no):
    with db.connect() as conn:
        rows = conn.execute(
            "SELECT * FROM shadow_cert WHERE batch_no=? ORDER BY id", (batch_no,)
        ).fetchall()
    return [dict(r) for r in rows]


def test_b1_intent_double_write_two_tracks_main_zero(fresh_db, scrap_fixture):
    """点签意图入旁路账册：双写两轨影子出厂条，主签章席零改。"""
    from services import certs_svc
    before = _cert_total(fresh_db)
    out = certs_svc.record_sign_intent({"batch_no": "BATC-PASS-1"}, "shiftlead")
    assert out["intent_no"]
    rows = _shadow_rows(fresh_db, "BATC-PASS-1")
    assert len(rows) == 2  # 双写
    assert {r["track"] for r in rows} == {"outbound", "archive"}  # 两轨
    assert all(r["intent_no"] == out["intent_no"] for r in rows)
    outbound = [r for r in rows if r["track"] == "outbound"][0]
    assert outbound["readonly"] == 0
    assert _cert_total(fresh_db) == before  # 主签章席零改


def test_b2_scrap_intent_sinks_readonly_archive(fresh_db, scrap_fixture):
    """报废条沉只读归档；仅非报废 EL 集合可进外发读引用。"""
    from services import certs_svc, lamin_gate
    certs_svc.record_sign_intent({"batch_no": "BATC-PASS-1"}, "shiftlead")
    certs_svc.record_sign_intent({"batch_no": "BATC-SCRAP-8"}, "shiftlead")
    rows = _shadow_rows(fresh_db, "BATC-SCRAP-8")
    assert len(rows) == 2
    assert all(r["readonly"] == 1 for r in rows)  # 沉只读
    refs = lamin_gate.outbound_refs()
    batches = {r["batch_no"] for r in refs["items"]}
    assert "BATC-PASS-1" in batches  # 非报废可进外发读引用
    assert "BATC-SCRAP-8" not in batches  # 禁止报废 EL 混入可签集合


def test_b3_sunk_shadow_readonly(fresh_db, scrap_fixture):
    """报废影子条只读：改写即拒。"""
    from services import certs_svc
    certs_svc.record_sign_intent({"batch_no": "BATC-SCRAP-8"}, "shiftlead")
    row = _shadow_rows(fresh_db, "BATC-SCRAP-8")[0]
    with pytest.raises(ValueError, match="只读"):
        certs_svc.amend_shadow(row["id"], "试图翻新", "shiftlead")


def test_b4_merge_queue_no_false_green(fresh_db, scrap_fixture):
    """边框合并队列同锁报废形态：报废片不得误标可签（假绿挂红）。"""
    from services import frames_svc
    frames_svc.create_item(
        {"frame_no": "FRAM-SCRAP-8", "batch_no": "BATC-SCRAP-8",
         "seal_mm": 3.0, "status": "未封", "note": ""},
        "fixture",
    )
    frames_svc.create_item(
        {"frame_no": "FRAM-PASS-1", "batch_no": "BATC-PASS-1",
         "seal_mm": 3.0, "status": "未封", "note": ""},
        "fixture",
    )
    q = frames_svc.merge_queue()
    by_batch = {i["batch_no"]: i for i in q["items"]}
    scrap_row = by_batch["BATC-SCRAP-8"]
    assert scrap_row["locked"] is True
    assert scrap_row["signable"] is False  # 假绿挂红
    assert "报废" in scrap_row["lock_reason"]
    assert by_batch["BATC-PASS-1"]["signable"] is True


def test_b5_cross_table_reconcile_same_source(fresh_db, scrap_fixture):
    """报废档与签章主边跨表联查：账实同源，偷签漏网即红。"""
    from services import certs_svc, lamin_gate
    certs_svc.sign_cert({"batch_no": "BATC-PASS-1", "power_w": 545.0}, "shiftlead")
    rep = lamin_gate.scrap_reconcile()
    assert rep["ok"] is True and rep["violations"] == []
    # 模拟偷签漏网：绕过写口直插正式证
    with fresh_db.connect() as conn:
        conn.execute(
            "INSERT INTO lamin_cert(cert_no, batch_no, power_w, status, note, actor,"
            " created_at, updated_at) VALUES ('CERT-STEALTH-9','BATC-SCRAP-8',550.0,"
            "'正式','偷签','x','2026-12-08','2026-12-08')"
        )
        conn.commit()
    rep2 = lamin_gate.scrap_reconcile()
    assert rep2["ok"] is False
    kinds = {v["kind"] for v in rep2["violations"]}
    assert "报废持证" in kinds
