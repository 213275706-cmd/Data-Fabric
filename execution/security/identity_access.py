"""Recheck the signed source field and current account on grant and delivery."""

import hashlib
import json
import sqlite3
from contextlib import closing
from pathlib import Path

from platform_core.storage import DomainError

# medsim.generate_base(seed=42), sorted patient_id/name pairs, not a filename heuristic.
DEMO_NAMES = "a2b0600c0881d9edd7a24248d62e040b7c1578ccffdec901da86622c0bfa8b1a"


def demo_names_match():
    import medsim

    path = Path(medsim.DATA_DIR) / "his.db"
    if path.is_symlink() or not path.is_file():
        return False
    try:
        with closing(sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True)) as db:
            if db.execute("SELECT count(*) FROM (SELECT 1 FROM patient LIMIT 181)").fetchone()[0] != 180:
                return False
            pairs = db.execute("SELECT patient_id,name FROM patient ORDER BY patient_id").fetchall()
        return hashlib.sha256(json.dumps(pairs).encode()).hexdigest() == DEMO_NAMES
    except (sqlite3.Error, TypeError, OSError):
        return False


def check_identity(security, requirements, subject):
    names = [item for item in requirements["identifier"].values() if item["output_name"] != "patient_id"]
    if not names:
        return
    accounts = getattr(security, "accounts", None)
    user = accounts.account(subject) if accounts else None
    if (
        not user
        or user.get("id") != subject
        or not user.get("enabled")
        or user.get("level") != 5
        or user.get("role") != "platform"
        or user.get("must_change_password")
    ):
        raise DomainError("当前账户未获姓名原值查看权限，请改用患者编号或申请专项使用", 403)
    for item in names:
        field = security.catalog_store.require("object", item["field_id"])
        if (field.get("source_id"), field.get("table"), field.get("name")) != ("his", "patient", "name"):
            raise DomainError("该身份字段需要数据方专项授权，不能使用模拟数据授权", 403)
    if security.store.environment != "demo" or not demo_names_match():
        raise DomainError("姓名来源未通过模拟数据核验，需要数据方专项授权，当前未开放原值", 403)
