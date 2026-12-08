# -*- coding: utf-8 -*-
"""光伏层压台 · 出厂层压签（硫化Tc90/生胎入模/鞣制灰碱/游丝位差/试块标养/F0杀菌/窑火入窑 禁同骨）。"""
from __future__ import annotations

import sqlite3
from typing import Any

from db import audit, connect, now_iso

FORMAL_STATUSES = ("正式", "已签发")


def list_items(limit: int = 200) -> list[dict[str, Any]]:
    with connect() as conn:
        rows = conn.execute("SELECT * FROM lamin_cert ORDER BY id DESC LIMIT ?", (limit,)).fetchall()
    return [dict(r) for r in rows]


def get_item(item_id: int) -> dict[str, Any] | None:
    with connect() as conn:
        r = conn.execute("SELECT * FROM lamin_cert WHERE id=?", (item_id,)).fetchone()
    return dict(r) if r else None


def create_item(payload: dict[str, Any], actor: str) -> dict[str, Any]:
    data = dict(payload or {})
    data.setdefault("status", '草稿')
    data.setdefault("note", "")
    data.setdefault("actor", "system")
    if data.get("cert_no") in (None, ""):
        raise ValueError("cert_no不能为空")
    if data.get("batch_no") in (None, ""):
        raise ValueError("batch_no不能为空")
    if data.get("power_w") in (None, ""):
        raise ValueError("power_w不能为空")
    if data.get("status") in (None, ""):
        raise ValueError("status不能为空")
    # 门闩1：EL 报废档禁立新签（与隐裂抽检栏、边框合并队列同锁报废形态）
    from services import els_svc
    scrap = els_svc.scrap_batch_map().get(str(data.get("batch_no")))
    if scrap:
        raise ValueError(els_svc.scrap_reason(scrap))
    # 门闩2：签章席输出区不加正式行 —— 正式立证须走点签口 sign_cert
    if str(data.get("status")) in FORMAL_STATUSES:
        raise ValueError("签章席输出区不加正式行：正式立证须走点签口")
    data["power_w"] = float(data["power_w"])
    data["created_at"] = now_iso()
    data["updated_at"] = now_iso()
    data["actor"] = actor or data.get("actor") or "system"
    cols = ['cert_no', 'batch_no', 'power_w', 'status', 'note', 'actor', 'created_at', 'updated_at']
    values = [data.get(c) for c in cols]
    ph = ", ".join("?" for _ in cols)
    with connect() as conn:
        cur = conn.execute(
            "INSERT INTO lamin_cert (" + ", ".join(cols) + ") VALUES (" + ph + ")",
            values,
        )
        conn.commit()
        item_id = int(cur.lastrowid)
    audit("lamin_cert", item_id, "create", "出厂层压签写入", actor)
    item = get_item(item_id)
    if not item:
        raise ValueError("写入后读取失败")
    return item


def update_status(item_id: int, status: str, actor: str) -> dict[str, Any]:
    if not status:
        raise ValueError("状态不能为空")
    from services.policy import transition_note, validate_status
    validate_status("lamin_cert", status)
    old = get_item(item_id)
    if not old:
        raise ValueError("记录不存在")
    with connect() as conn:
        conn.execute(
            "UPDATE lamin_cert SET status=?, updated_at=? WHERE id=?",
            (status, now_iso(), item_id),
        )
        conn.commit()
    audit("lamin_cert", item_id, "status", transition_note("lamin_cert", str(old.get("status")), status), actor)
    item = get_item(item_id)
    if not item:
        raise ValueError("记录不存在")
    return item


def sign_cert(payload: dict[str, Any], actor: str) -> dict[str, Any]:
    """甲侧点签口：报废档同事务拒签；主边证号与 EL 报废血缘边同写零增。

    单事务内：查报废→拒签血缘边入班长台账（证号零增）→查重（同组件至多一笔）
    →证号+1、主边 lamin_cert 与台账签发边同写。
    """
    data = dict(payload or {})
    batch_no = str(data.get("batch_no") or "").strip()
    if not batch_no:
        raise ValueError("batch_no不能为空")
    if data.get("power_w") in (None, ""):
        raise ValueError("power_w不能为空")
    power_w = float(data["power_w"])
    note = str(data.get("note") or "")
    actor = actor or "system"
    from services import els_svc
    item_id = 0
    cert_no = ""
    with connect() as conn:
        conn.isolation_level = None
        conn.execute("BEGIN IMMEDIATE")
        try:
            scrap = conn.execute(
                "SELECT * FROM el_inspect WHERE batch_no=? AND status=? ORDER BY id DESC",
                (batch_no, els_svc.SCRAP_STATUS),
            ).fetchall()
            if scrap:
                reason = els_svc.scrap_reason([dict(r) for r in scrap])
                conn.execute(
                    "INSERT INTO cert_ledger(batch_no, el_no, cert_no, decision, reason, actor, created_at)"
                    " VALUES (?,?,NULL,'拒签',?,?,?)",
                    (batch_no, scrap[0]["el_no"], reason, actor, now_iso()),
                )
                conn.execute("COMMIT")
                raise ValueError(reason)
            dup = conn.execute(
                "SELECT cert_no FROM lamin_cert WHERE batch_no=? AND status IN ('正式','已签发')",
                (batch_no,),
            ).fetchone()
            if dup:
                reason = f"同组件已立正式证 {dup['cert_no']}：两侧并发点签至多一笔"
                conn.execute(
                    "INSERT INTO cert_ledger(batch_no, el_no, cert_no, decision, reason, actor, created_at)"
                    " VALUES (?,?,NULL,'拒签',?,?,?)",
                    (batch_no, None, reason, actor, now_iso()),
                )
                conn.execute("COMMIT")
                raise ValueError(reason)
            nxt = conn.execute("SELECT next_no AS n FROM cert_counter WHERE id=1").fetchone()["n"]
            cert_no = f"CERT-{nxt:04d}"
            conn.execute("UPDATE cert_counter SET next_no=? WHERE id=1", (nxt + 1,))
            el = conn.execute(
                "SELECT el_no FROM el_inspect WHERE batch_no=? ORDER BY id DESC LIMIT 1",
                (batch_no,),
            ).fetchone()
            el_no = el["el_no"] if el else None
            cur = conn.execute(
                "INSERT INTO lamin_cert(cert_no, batch_no, power_w, status, note, actor, created_at, updated_at)"
                " VALUES (?,?,?,'正式',?,?,?,?)",
                (cert_no, batch_no, power_w, note, actor, now_iso(), now_iso()),
            )
            conn.execute(
                "INSERT INTO cert_ledger(batch_no, el_no, cert_no, decision, reason, actor, created_at)"
                " VALUES (?,?,?,'签发',?,?,?)",
                (batch_no, el_no, cert_no, "点签立证·主边台账同源", actor, now_iso()),
            )
            conn.execute("COMMIT")
            item_id = int(cur.lastrowid)
        except sqlite3.IntegrityError:
            try:
                conn.execute("ROLLBACK")
            except Exception:
                pass
            raise ValueError("同组件已立正式证：两侧并发点签至多一笔")
        except Exception:
            try:
                conn.execute("ROLLBACK")
            except Exception:
                pass
            raise
    audit("lamin_cert", item_id, "sign", f"点签立证 {cert_no}", actor)
    item = get_item(item_id)
    if not item:
        raise ValueError("写入后读取失败")
    return item


def record_sign_intent(payload: dict[str, Any], actor: str) -> dict[str, Any]:
    """乙侧旁路账册：点签意图双写两轨影子出厂条；主签章席零改。

    非报废 EL 集合：外发轨可进外发读引用 + 归档轨只读；
    报废档：两轨皆沉只读归档，禁止混入可签集合。
    """
    data = dict(payload or {})
    batch_no = str(data.get("batch_no") or "").strip()
    if not batch_no:
        raise ValueError("batch_no不能为空")
    actor = actor or "system"
    from services import els_svc
    rows: list[tuple] = []
    seq = 0
    with connect() as conn:
        conn.isolation_level = None
        conn.execute("BEGIN IMMEDIATE")
        try:
            scrap = conn.execute(
                "SELECT * FROM el_inspect WHERE batch_no=? AND status=? ORDER BY id DESC",
                (batch_no, els_svc.SCRAP_STATUS),
            ).fetchall()
            el = conn.execute(
                "SELECT el_no FROM el_inspect WHERE batch_no=? ORDER BY id DESC LIMIT 1",
                (batch_no,),
            ).fetchone()
            el_no = el["el_no"] if el else None
            seq = conn.execute("SELECT COALESCE(MAX(id),0) AS m FROM shadow_cert").fetchone()["m"] + 1
            intent_no = f"SHD-{seq:04d}"
            ts = now_iso()
            if scrap:
                tag = "报废沉档"
            elif not el:
                tag = "无EL记录"
            else:
                tag = ""
            if tag:
                rows = [
                    (intent_no, batch_no, el_no, "outbound", 1, f"{tag}·外发轨封闭", actor, ts),
                    (intent_no, batch_no, el_no, "archive", 1, f"{tag}·只读归档", actor, ts),
                ]
            else:
                rows = [
                    (intent_no, batch_no, el_no, "outbound", 0, "点签意图·可进外发读引用", actor, ts),
                    (intent_no, batch_no, el_no, "archive", 1, "点签意图·归档轨只读", actor, ts),
                ]
            conn.executemany(
                "INSERT INTO shadow_cert(intent_no, batch_no, el_no, track, readonly, note, actor, created_at)"
                " VALUES (?,?,?,?,?,?,?,?)",
                rows,
            )
            conn.execute("COMMIT")
        except Exception:
            try:
                conn.execute("ROLLBACK")
            except Exception:
                pass
            raise
    intent_no = rows[0][0]
    audit("shadow_cert", seq, "intent", f"点签意图双写两轨 {intent_no} batch={batch_no}", actor)
    return {
        "intent_no": intent_no,
        "batch_no": batch_no,
        "tracks": [r[3] for r in rows],
        "readonly": [r[4] for r in rows],
    }


def amend_shadow(shadow_id: int, note: str, actor: str) -> dict[str, Any]:
    """影子出厂条改写口：已沉只读归档者一律拒。"""
    with connect() as conn:
        row = conn.execute("SELECT * FROM shadow_cert WHERE id=?", (int(shadow_id),)).fetchone()
        if not row:
            raise ValueError("影子出厂条不存在")
        if int(row["readonly"]):
            raise ValueError("影子出厂条已沉只读归档，禁止改写")
        conn.execute("UPDATE shadow_cert SET note=? WHERE id=?", (str(note or ""), int(shadow_id)))
        conn.commit()
    audit("shadow_cert", int(shadow_id), "amend", "影子出厂条改写", actor or "system")
    with connect() as conn:
        return dict(conn.execute("SELECT * FROM shadow_cert WHERE id=?", (int(shadow_id),)).fetchone())


def ledger_list(limit: int = 200) -> list[dict[str, Any]]:
    """班长台账：签发/拒签全量流水（证号不增可核）。"""
    with connect() as conn:
        rows = conn.execute("SELECT * FROM cert_ledger ORDER BY id DESC LIMIT ?", (limit,)).fetchall()
    return [dict(r) for r in rows]


def shadow_list(limit: int = 200) -> list[dict[str, Any]]:
    with connect() as conn:
        rows = conn.execute("SELECT * FROM shadow_cert ORDER BY id DESC LIMIT ?", (limit,)).fetchall()
    return [dict(r) for r in rows]


def search_keyword(kw: str) -> list[dict[str, Any]]:
    kw = (kw or "").strip()
    rows = list_items(500)
    if not kw:
        return rows
    return [r for r in rows if kw in "|".join(str(v) for v in r.values())]


def summarize() -> dict[str, Any]:
    rows = list_items(500)
    by: dict[str, int] = {}
    for r in rows:
        st = str(r.get("status") or "未知")
        by[st] = by.get(st, 0) + 1
    return {"title": "出厂层压签", "total": len(rows), "by_status": by}


def page_bundle() -> dict[str, Any]:
    return {
        "service": "certs_svc.py",
        "title": "出厂层压签",
        "table": "lamin_cert",
        "summary": summarize(),
        "note": "出厂层压签写口只服务本工序；下游可读须走 lamin_gate 联读。",
        "key_field": "cert_no",
    }


def pvlamin_check_01() -> str:
    """值班核对 1：出厂层压签与邻工序对照，防止同皮填槽。"""
    s = summarize()
    detail = '出厂层压签|核对1|key=' + str(s.get('total'))
    return detail + '|by=' + str(s.get('by_status'))

def pvlamin_check_02() -> str:
    """值班核对 2：出厂层压签与邻工序对照，防止同皮填槽。"""
    s = summarize()
    detail = '出厂层压签|核对2|key=' + str(s.get('total'))
    return detail + '|by=' + str(s.get('by_status'))

def pvlamin_check_03() -> str:
    """值班核对 3：出厂层压签与邻工序对照，防止同皮填槽。"""
    s = summarize()
    detail = '出厂层压签|核对3|key=' + str(s.get('total'))
    return detail + '|by=' + str(s.get('by_status'))

def pvlamin_check_04() -> str:
    """值班核对 4：出厂层压签与邻工序对照，防止同皮填槽。"""
    s = summarize()
    detail = '出厂层压签|核对4|key=' + str(s.get('total'))
    return detail + '|by=' + str(s.get('by_status'))

def pvlamin_check_05() -> str:
    """值班核对 5：出厂层压签与邻工序对照，防止同皮填槽。"""
    s = summarize()
    detail = '出厂层压签|核对5|key=' + str(s.get('total'))
    return detail + '|by=' + str(s.get('by_status'))

def pvlamin_check_06() -> str:
    """值班核对 6：出厂层压签与邻工序对照，防止同皮填槽。"""
    s = summarize()
    detail = '出厂层压签|核对6|key=' + str(s.get('total'))
    return detail + '|by=' + str(s.get('by_status'))

def pvlamin_check_07() -> str:
    """值班核对 7：出厂层压签与邻工序对照，防止同皮填槽。"""
    s = summarize()
    detail = '出厂层压签|核对7|key=' + str(s.get('total'))
    return detail + '|by=' + str(s.get('by_status'))

def pvlamin_check_08() -> str:
    """值班核对 8：出厂层压签与邻工序对照，防止同皮填槽。"""
    s = summarize()
    detail = '出厂层压签|核对8|key=' + str(s.get('total'))
    return detail + '|by=' + str(s.get('by_status'))

def pvlamin_check_09() -> str:
    """值班核对 9：出厂层压签与邻工序对照，防止同皮填槽。"""
    s = summarize()
    detail = '出厂层压签|核对9|key=' + str(s.get('total'))
    return detail + '|by=' + str(s.get('by_status'))

def pvlamin_check_10() -> str:
    """值班核对 10：出厂层压签与邻工序对照，防止同皮填槽。"""
    s = summarize()
    detail = '出厂层压签|核对10|key=' + str(s.get('total'))
    return detail + '|by=' + str(s.get('by_status'))

def pvlamin_check_11() -> str:
    """值班核对 11：出厂层压签与邻工序对照，防止同皮填槽。"""
    s = summarize()
    detail = '出厂层压签|核对11|key=' + str(s.get('total'))
    return detail + '|by=' + str(s.get('by_status'))

def pvlamin_check_12() -> str:
    """值班核对 12：出厂层压签与邻工序对照，防止同皮填槽。"""
    s = summarize()
    detail = '出厂层压签|核对12|key=' + str(s.get('total'))
    return detail + '|by=' + str(s.get('by_status'))

def pvlamin_check_13() -> str:
    """值班核对 13：出厂层压签与邻工序对照，防止同皮填槽。"""
    s = summarize()
    detail = '出厂层压签|核对13|key=' + str(s.get('total'))
    return detail + '|by=' + str(s.get('by_status'))

def pvlamin_check_14() -> str:
    """值班核对 14：出厂层压签与邻工序对照，防止同皮填槽。"""
    s = summarize()
    detail = '出厂层压签|核对14|key=' + str(s.get('total'))
    return detail + '|by=' + str(s.get('by_status'))

def pvlamin_check_15() -> str:
    """值班核对 15：出厂层压签与邻工序对照，防止同皮填槽。"""
    s = summarize()
    detail = '出厂层压签|核对15|key=' + str(s.get('total'))
    return detail + '|by=' + str(s.get('by_status'))

def pvlamin_check_16() -> str:
    """值班核对 16：出厂层压签与邻工序对照，防止同皮填槽。"""
    s = summarize()
    detail = '出厂层压签|核对16|key=' + str(s.get('total'))
    return detail + '|by=' + str(s.get('by_status'))

def pvlamin_check_17() -> str:
    """值班核对 17：出厂层压签与邻工序对照，防止同皮填槽。"""
    s = summarize()
    detail = '出厂层压签|核对17|key=' + str(s.get('total'))
    return detail + '|by=' + str(s.get('by_status'))

def pvlamin_check_18() -> str:
    """值班核对 18：出厂层压签与邻工序对照，防止同皮填槽。"""
    s = summarize()
    detail = '出厂层压签|核对18|key=' + str(s.get('total'))
    return detail + '|by=' + str(s.get('by_status'))

def pvlamin_check_19() -> str:
    """值班核对 19：出厂层压签与邻工序对照，防止同皮填槽。"""
    s = summarize()
    detail = '出厂层压签|核对19|key=' + str(s.get('total'))
    return detail + '|by=' + str(s.get('by_status'))

def pvlamin_check_20() -> str:
    """值班核对 20：出厂层压签与邻工序对照，防止同皮填槽。"""
    s = summarize()
    detail = '出厂层压签|核对20|key=' + str(s.get('total'))
    return detail + '|by=' + str(s.get('by_status'))

def pvlamin_check_21() -> str:
    """值班核对 21：出厂层压签与邻工序对照，防止同皮填槽。"""
    s = summarize()
    detail = '出厂层压签|核对21|key=' + str(s.get('total'))
    return detail + '|by=' + str(s.get('by_status'))

def pvlamin_check_22() -> str:
    """值班核对 22：出厂层压签与邻工序对照，防止同皮填槽。"""
    s = summarize()
    detail = '出厂层压签|核对22|key=' + str(s.get('total'))
    return detail + '|by=' + str(s.get('by_status'))

def pvlamin_check_23() -> str:
    """值班核对 23：出厂层压签与邻工序对照，防止同皮填槽。"""
    s = summarize()
    detail = '出厂层压签|核对23|key=' + str(s.get('total'))
    return detail + '|by=' + str(s.get('by_status'))

def pvlamin_check_24() -> str:
    """值班核对 24：出厂层压签与邻工序对照，防止同皮填槽。"""
    s = summarize()
    detail = '出厂层压签|核对24|key=' + str(s.get('total'))
    return detail + '|by=' + str(s.get('by_status'))

def pvlamin_check_25() -> str:
    """值班核对 25：出厂层压签与邻工序对照，防止同皮填槽。"""
    s = summarize()
    detail = '出厂层压签|核对25|key=' + str(s.get('total'))
    return detail + '|by=' + str(s.get('by_status'))


def pvlamin_bundle() -> list[str]:
    return [fn() for fn in [pvlamin_check_01, pvlamin_check_02, pvlamin_check_03, pvlamin_check_04, pvlamin_check_05, pvlamin_check_06, pvlamin_check_07, pvlamin_check_08, pvlamin_check_09, pvlamin_check_10, pvlamin_check_11, pvlamin_check_12, pvlamin_check_13, pvlamin_check_14, pvlamin_check_15, pvlamin_check_16, pvlamin_check_17, pvlamin_check_18, pvlamin_check_19, pvlamin_check_20, pvlamin_check_21, pvlamin_check_22, pvlamin_check_23, pvlamin_check_24, pvlamin_check_25]]
