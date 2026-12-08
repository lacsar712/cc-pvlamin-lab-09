# -*- coding: utf-8 -*-
"""失败测甲：正式证已立隐裂仍报废。

甲侧门闩：报废档同事务拒签；主边证号与 EL 报废血缘边同写零增；
报废档不被翻新；固化工序禁预绑签章；签章席输出区不加正式行。
"""
from __future__ import annotations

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


def test_a1_scrap_batch_stealth_sign_blocked(fresh_db, scrap_fixture):
    """夹具 EL-SCRAP-8 复现报废偷签：报废档竟可立正式证 → 挂红。"""
    from services import certs_svc
    with pytest.raises(ValueError, match="报废"):
        certs_svc.create_item(
            {
                "cert_no": "CERT-STEALTH-1",
                "batch_no": "BATC-SCRAP-8",
                "power_w": 550.0,
                "status": "正式",
                "note": "偷签",
            },
            "shiftlead",
        )
    assert _cert_count(fresh_db, "BATC-SCRAP-8") == 0


def test_a2_sign_cert_same_tx_reject_zero_increment(fresh_db, scrap_fixture):
    """同事务拒签：主边零写、证号零增、EL 报废血缘边同写入班长台账。"""
    from services import certs_svc
    before = _next_cert_no(fresh_db)
    with pytest.raises(ValueError, match="报废"):
        certs_svc.sign_cert({"batch_no": "BATC-SCRAP-8", "power_w": 550.0}, "shiftlead")
    assert _cert_count(fresh_db, "BATC-SCRAP-8") == 0  # 主边零写
    assert _next_cert_no(fresh_db) == before  # 证号零增
    rows = _ledger(fresh_db, "BATC-SCRAP-8")
    assert len(rows) == 1 and rows[0]["decision"] == "拒签"  # 血缘边同写
    assert rows[0]["el_no"] == "EL-SCRAP-8"  # 报废缘由挂 EL 工位详情
    assert "隐裂" in (rows[0]["reason"] or "")
    assert rows[0]["cert_no"] in (None, "")


def test_a3_scrap_record_not_refurbished(fresh_db, scrap_fixture):
    """报废档不被翻新。"""
    from services import els_svc
    el_id = scrap_fixture["scrap"]["id"]
    with pytest.raises(ValueError, match="翻新"):
        els_svc.update_status(el_id, "已完成", "shiftlead")
    item = els_svc.get_item(el_id)
    assert item["status"] == "报废"


def test_a4_cure_zone_prebind_rejected(fresh_db, scrap_fixture):
    """固化工序禁预绑签章。"""
    from services import cures_svc
    zone = cures_svc.create_item(
        {
            "zone_no": "ZONE-SCRAP-8",
            "batch_no": "BATC-SCRAP-8",
            "hold_c": 145.0,
            "status": "升温中",
            "note": "",
        },
        "fixture",
    )
    with pytest.raises(ValueError, match="报废"):
        cures_svc.prebind_cert(zone["id"], "CERT-STEALTH-2", "shiftlead")


def test_a5_pass_batch_sign_ok_double_write(fresh_db, scrap_fixture):
    """对照组：非报废档点签成功，主边+台账双写同源，证号恰增一。"""
    from services import certs_svc
    before = _next_cert_no(fresh_db)
    item = certs_svc.sign_cert({"batch_no": "BATC-PASS-1", "power_w": 545.0}, "shiftlead")
    assert item["status"] == "正式"
    assert _next_cert_no(fresh_db) == before + 1
    rows = _ledger(fresh_db, "BATC-PASS-1")
    assert len(rows) == 1 and rows[0]["decision"] == "签发"
    assert rows[0]["cert_no"] == item["cert_no"]
    assert rows[0]["el_no"] == "EL-PASS-1"
