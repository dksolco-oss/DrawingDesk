"""Check the planned high-use fields against the current append-only ledger."""

from collections import Counter
from contextlib import closing

from common import load
from intake_workflow import coordinate, register
from ledger import connect, source_current
from mapping import refresh_map


def check(root, plan_path):
    sheets, sets = register(root)
    intake_result = coordinate(root, sheets, sets, require_complete=True)
    refresh_map(root)
    plan = load(plan_path)
    tables = plan["tables"]
    if not tables and not plan.get("no_high_use_reason", "").strip():
        raise ValueError("List the high-use tables, or document why this set has none.")
    expected = set()
    missing = []
    status = Counter()
    with closing(connect(root)) as db:
        if {r[0] for r in db.execute("select page_id from pages")} != set(sheets):
            raise ValueError(
                "The verification map does not cover the physical register."
            )
        checked_pages = {}
        for table in tables:
            pid, scope = table["page_id"], table["scope"]
            if pid not in checked_pages:
                checked_pages[pid] = source_current(root, db, pid)
            if table["sha"] != checked_pages[pid]["sha"]:
                raise ValueError("High-use plan refers to a different issue: " + pid)
            if not table["rows"] or not scope.strip():
                raise ValueError("List the physical rows and their scope.")
            for row in table["rows"]:
                key, fields = (
                    (row, table.get("fields"))
                    if isinstance(row, str)
                    else (row["key"], row.get("fields", table.get("fields")))
                )
                if not key.strip() or not fields or not isinstance(fields, list):
                    raise ValueError(
                        "Each planned row needs an identity and named fields."
                    )
                for field in fields:
                    addr = (pid, scope, key, field)
                    if (
                        addr in expected
                        or not isinstance(field, str)
                        or not field.strip()
                    ):
                        raise ValueError(f"Invalid or duplicate planned field: {addr}")
                    expected.add(addr)
                    hit = db.execute(
                        "select status from current_checks where page_id=? and scope=? and row_key=? and field=?",
                        addr,
                    ).fetchone()
                    if hit:
                        status[hit[0]] += 1
                    else:
                        missing.append("/".join(addr))
        if (
            db.execute("pragma integrity_check").fetchone()[0] != "ok"
            or db.execute("pragma foreign_key_check").fetchone()
        ):
            raise ValueError("Verification ledger integrity check failed.")
    if missing:
        raise ValueError(
            f"{len(missing)} planned fields still need a source check. First: {missing[0]}"
        )
    return f"{intake_result}\nHigh-use review: {len(expected)} planned fields checked; {dict(status)}."
