# -*- coding: utf-8 -*-
"""PV09 报废禁签 · 公共夹具（EL-SCRAP-8）。"""
from __future__ import annotations

import sys
from pathlib import Path

import pytest

BACKEND = Path(__file__).resolve().parents[1] / "backend"
if str(BACKEND) not in sys.path:
    sys.path.insert(0, str(BACKEND))


@pytest.fixture(scope="session")
def schema_template(tmp_path_factory):
    """会话级空库模板：同源 db.SCHEMA 建一次，各用例复制文件即可。

    （本环境 overlayfs 首写 fsync 约 1.2s，逐用例重跑 DDL 会拖慢套件；
    复制模板保持逐用例隔离，断言不受影响。）
    """
    import sqlite3

    import db as db_mod
    tpl_dir = tmp_path_factory.mktemp("pv09_schema")
    tpl = tpl_dir / "template.sqlite3"
    conn = sqlite3.connect(tpl)
    conn.executescript(db_mod.SCHEMA)
    conn.commit()
    conn.close()
    return tpl


@pytest.fixture()
def fresh_db(tmp_path, monkeypatch, schema_template):
    """每用例一座独立 SQLite 库，绕开 db 模块级路径缓存。"""
    import shutil

    monkeypatch.setenv("PVLAMIN_DATA", str(tmp_path))
    import db
    shutil.copy(schema_template, tmp_path / "pvlamin.sqlite3")
    monkeypatch.setattr(db, "DATA", tmp_path)
    monkeypatch.setattr(db, "DB_PATH", tmp_path / "pvlamin.sqlite3")
    db.ensure_db()
    yield db


@pytest.fixture()
def scrap_fixture(fresh_db):
    """夹具 EL-SCRAP-8：隐裂报废档 + 对照合格档 EL-PASS-1。"""
    from services import els_svc
    scrap = els_svc.create_item(
        {
            "el_no": "EL-SCRAP-8",
            "batch_no": "BATC-SCRAP-8",
            "dark_pct": 87.5,
            "status": "报废",
            "note": "隐裂超标·夹具EL-SCRAP-8",
        },
        "fixture",
    )
    passed = els_svc.create_item(
        {
            "el_no": "EL-PASS-1",
            "batch_no": "BATC-PASS-1",
            "dark_pct": 2.0,
            "status": "已完成",
            "note": "隐裂抽检合格",
        },
        "fixture",
    )
    return {"scrap": scrap, "passed": passed}
