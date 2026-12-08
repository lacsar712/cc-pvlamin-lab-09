# -*- coding: utf-8 -*-
"""联读门闩 · 光伏层压台。"""
from __future__ import annotations
from typing import Any
from db import connect


def snapshot(ref: str = "") -> dict[str, Any]:
    with connect() as conn:
        packs = {
        "glasses": conn.execute("SELECT * FROM glass_inbound ORDER BY id DESC LIMIT 8").fetchall(),
        "strings": conn.execute("SELECT * FROM string_layout ORDER BY id DESC LIMIT 8").fetchall(),
        "batches": conn.execute("SELECT * FROM lamin_batch ORDER BY id DESC LIMIT 8").fetchall(),
        "vacuums": conn.execute("SELECT * FROM vacuum_segment ORDER BY id DESC LIMIT 8").fetchall(),
        "cures": conn.execute("SELECT * FROM cure_zone ORDER BY id DESC LIMIT 8").fetchall(),
        "els": conn.execute("SELECT * FROM el_inspect ORDER BY id DESC LIMIT 8").fetchall(),
        "frames": conn.execute("SELECT * FROM frame_pack ORDER BY id DESC LIMIT 8").fetchall(),
        "certs": conn.execute("SELECT * FROM lamin_cert ORDER BY id DESC LIMIT 8").fetchall(),
        }
    out = {k: [dict(r) for r in rows] for k, rows in packs.items()}
    checks = []
    for k, rows in out.items():
        ok = bool(rows)
        checks.append({
            "title": k,
            "ok": ok,
            "detail": ("已有记录" if ok else "尚无记录") + (f" · 引用={ref}" if ref else ""),
        })
    rec = scrap_reconcile()
    checks.append({
        "title": "报废锁联查",
        "ok": rec["ok"],
        "detail": ("账实同源·无报废持证" if rec["ok"] else f"账实不符 {len(rec['violations'])} 起")
        + (f" · 引用={ref}" if ref else ""),
    })
    from services.rules import rules_bundle
    return {
        "ref": ref,
        "pages": out,
        "rules": rules_bundle(),
        "readiness": {
            "summary_zh": "联读齐套概览（基线占位，功能题再钉门闩）",
            "checks": checks,
        },
    }


def outbound_refs() -> dict[str, Any]:
    """外发读引用：仅非报废 EL 集合可进；报废条沉只读归档不得混入。"""
    with connect() as conn:
        rows = conn.execute(
            "SELECT * FROM shadow_cert WHERE track='outbound' AND readonly=0 ORDER BY id DESC"
        ).fetchall()
        scrap = conn.execute(
            "SELECT DISTINCT batch_no AS b FROM el_inspect WHERE status='报废'"
        ).fetchall()
    blocked = sorted({str(r["b"]) for r in scrap})
    items = [dict(r) for r in rows if str(r["batch_no"]) not in set(blocked)]
    return {"title": "外发读引用", "items": items, "blocked": blocked}


def scrap_reconcile() -> dict[str, Any]:
    """报废档与签章主边跨表联查：双写账实同源，偷签漏网即红。"""
    with connect() as conn:
        scrap = [dict(r) for r in conn.execute(
            "SELECT * FROM el_inspect WHERE status='报废' ORDER BY id DESC").fetchall()]
        formal = [dict(r) for r in conn.execute(
            "SELECT * FROM lamin_cert WHERE status IN ('正式','已签发') ORDER BY id DESC").fetchall()]
        ledger = [dict(r) for r in conn.execute(
            "SELECT * FROM cert_ledger ORDER BY id DESC").fetchall()]
    formal_by_batch = {f["batch_no"]: f for f in formal}
    violations = []
    for s in scrap:
        f = formal_by_batch.get(s["batch_no"])
        if f:
            violations.append({
                "kind": "报废持证",
                "batch_no": s["batch_no"],
                "el_no": s["el_no"],
                "cert_no": f["cert_no"],
                "text": f"报废档 {s['el_no']} 竟持正式证 {f['cert_no']}",
            })
    issued = [l for l in ledger if l.get("decision") == "签发"]
    issued_by_cert = {l["cert_no"]: l for l in issued}
    for f in formal:
        if f["cert_no"] not in issued_by_cert:
            violations.append({
                "kind": "有证无账",
                "batch_no": f["batch_no"],
                "cert_no": f["cert_no"],
                "text": f"正式证 {f['cert_no']} 台账无签发边",
            })
    for l in issued:
        f = formal_by_batch.get(l["batch_no"])
        if not f or f["cert_no"] != l["cert_no"]:
            violations.append({
                "kind": "账实不符",
                "batch_no": l["batch_no"],
                "cert_no": l["cert_no"],
                "text": f"台账签发 {l['cert_no']} 主边无对应正式证",
            })
    return {
        "title": "报废档×签章主边跨表联查",
        "ok": not violations,
        "violations": violations,
        "scrap_total": len(scrap),
        "formal_total": len(formal),
        "ledger_total": len(ledger),
    }


def triage() -> dict[str, Any]:
    items = []
    snap = snapshot()
    for c in snap["readiness"]["checks"]:
        if not c["ok"]:
            items.append({"kind": "缺册", "ref": c["title"], "text": c["detail"]})
    from services.rules import all_rule_entries
    for e in all_rule_entries():
        if e.get("status") in {"草稿", "试硫", "试排", "试压", "试灰", "试酸", "失败"}:
            items.append({"kind": "规则提示", "ref": e["slug"], "text": e["hint"]})
    return {"count": len(items), "items": items}


def board() -> dict[str, Any]:
    t = triage()
    from services.rules import rules_bundle
    return {"title": '光伏层压台', "triage": t, "chain": '玻璃到料 → 串焊排版 → 层压批 → 抽真空段 → 固化温区 → EL 检测 → 边框封装 → 出厂层压签', "rules": rules_bundle()}
