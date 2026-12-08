#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""报废禁签并发双请求脚本 · PV09

夹具 EL-SCRAP-8（隐裂报废档）就位后，对同报废组件并发双点签：
  - 两路皆须 409 拒签（EL报废档禁立新签）
  - 主边 lamin_cert 零写、证号零增
  - 班长台账双拒、报废缘由挂 EL 工位详情
  - 跨表联查账实同源 ok=true；外发读引用不含报废批

用法：python3 scripts/pv09_double_sign.py [--base http://127.0.0.1:14508]
退出码：0=全过，1=有红。
"""
from __future__ import annotations

import argparse
import json
import sys
import urllib.request
from concurrent.futures import ThreadPoolExecutor

EL_NO = "EL-SCRAP-8"
BATCH = "BATC-SCRAP-8"


def call(base: str, method: str, path: str, token: str = "", body: dict | None = None):
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(base + path, data=data, method=method)
    req.add_header("Content-Type", "application/json")
    if token:
        req.add_header("X-Pvlamin-Token", token)
    try:
        with urllib.request.urlopen(req, timeout=10) as resp:
            return resp.status, json.loads(resp.read().decode() or "{}")
    except urllib.error.HTTPError as e:
        try:
            return e.code, json.loads(e.read().decode() or "{}")
        except Exception:
            return e.code, {}


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--base", default="http://127.0.0.1:14508")
    args = ap.parse_args()
    base = args.base.rstrip("/")
    fails: list[str] = []

    def check(name: str, ok: bool, detail: str = "") -> None:
        print(("PASS " if ok else "RED  ") + name + (f" · {detail}" if detail else ""))
        if not ok:
            fails.append(name)

    st, body = call(base, "POST", "/api/login", body={"username": "dispatcher", "password": "pvlamin"})
    token = str((body or {}).get("token") or "")
    check("登录 dispatcher", st == 200 and bool(token), f"http={st}")

    # 夹具 EL-SCRAP-8：已存在则复用（报废档不被翻新，重复跑安全）
    st, body = call(base, "GET", "/api/els", token)
    have = [r for r in (body or {}).get("items", []) if r.get("el_no") == EL_NO]
    if not have:
        st, body = call(base, "POST", "/api/els", token, {
            "el_no": EL_NO, "batch_no": BATCH, "dark_pct": 87.5,
            "status": "报废", "note": "隐裂超标·夹具EL-SCRAP-8",
        })
        check("夹具 EL-SCRAP-8 就位", st == 200, f"http={st}")
    else:
        check("夹具 EL-SCRAP-8 就位", True, "已存在·复用")

    # 同报废组件并发双点签
    with ThreadPoolExecutor(max_workers=2) as ex:
        results = list(ex.map(
            lambda _: call(base, "POST", "/api/certs/sign", token,
                           {"batch_no": BATCH, "power_w": 550.0}),
            range(2),
        ))
    both_409 = all(st == 409 for st, _ in results)
    msgs = " | ".join(str((b or {}).get("error") or "")[:60] for _, b in results)
    check("并发双点签皆拒(409)", both_409, msgs)

    # 主边零写
    st, body = call(base, "GET", "/api/certs", token)
    certs = [r for r in (body or {}).get("items", []) if r.get("batch_no") == BATCH]
    check("主边零写(报废批无证)", st == 200 and not certs, f"certs={len(certs)}")

    # 班长台账双拒、缘由挂 EL 工位
    st, body = call(base, "GET", "/api/certs/ledger", token)
    rej = [r for r in (body or {}).get("items", [])
           if r.get("batch_no") == BATCH and r.get("decision") == "拒签"]
    reason_ok = all(r.get("el_no") == EL_NO and "隐裂" in str(r.get("reason") or "") for r in rej)
    no_cert_no = all(not r.get("cert_no") for r in rej)
    check("台账双拒·证号零增", st == 200 and len(rej) >= 2 and no_cert_no, f"拒签={len(rej)}")
    check("报废缘由挂EL工位详情", reason_ok, (rej[0].get("reason") or "")[:60] if rej else "无拒签行")

    # 跨表联查账实同源
    st, body = call(base, "GET", "/api/gate/reconcile", token)
    check("报废档×签章主边联查 ok", st == 200 and body.get("ok") is True,
          f"violations={len(body.get('violations') or [])}")

    # 外发读引用不含报废批
    st, body = call(base, "GET", "/api/gate/outbound", token)
    outs = {r.get("batch_no") for r in (body or {}).get("items", [])}
    check("报废批不入外发读引用", st == 200 and BATCH not in outs, f"outbound={len(outs)}")

    print("—" * 40)
    if fails:
        print(f"挂红 {len(fails)} 项: " + ", ".join(fails))
        return 1
    print("全绿：报废禁签并发双请求核验通过")
    return 0


if __name__ == "__main__":
    sys.exit(main())
