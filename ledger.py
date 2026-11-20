"""Query verified readings, locate mapped source regions, and append source-checked facts."""

import hashlib
import json
import math
from common import compact_json as j, within, rows_from_file
import sqlite3
from datetime import datetime, timezone


def connect(root, *, write=False):
    db = sqlite3.connect(
        within(root, root / "Verification" / "verified.sqlite").as_uri()
        + ("?mode=rw" if write else "?mode=ro"),
        uri=True,
        timeout=20,
    )
    db.row_factory = sqlite3.Row
    db.execute("PRAGMA foreign_keys=ON")
    return db


def baseline(root, trade, page):
    path = within(root, root / "packets" / trade / "pages" / page / "records.jsonl")
    return {r["record_id"]: r for r in rows_from_file(path)}


def source_current(root, db, page):
    # The live register is cheap to read. Hash the actual PDF when its file metadata changes.
    row = db.execute(
        "select p.*,s.file_path,s.bytes,s.mtime_ns from pages p join sources s using(sha) where page_id=?",
        (page,),
    ).fetchone()
    if row is None:
        raise ValueError("Unknown page: " + page)
    return validate_registered_source(root, row, page)


def validate_registered_source(root, row, page):
    catalog = rows_from_file(root / "register/sets.jsonl")
    source = next((s for s in catalog if s["set_id"] == row["set_id"]), None)
    if source is None or source["sha256"] != row["sha"]:
        raise ValueError(
            "Registered source changed; map the revised issue and verify it separately."
        )
    registered_pages = rows_from_file(root / "register/sheets.jsonl")
    if not any(
        s["page_id"] == page
        and s["set_id"] == row["set_id"]
        and s["page"] == row["pdf_page"]
        and s["sheet"] == row["sheet"]
        for s in registered_pages
    ):
        raise ValueError("Page identity changed; refresh the map.")
    path = (root / source["local_pdf"]).resolve()
    st = path.stat()
    if (
        str(path) != row["file_path"]
        or st.st_size != row["bytes"]
        or st.st_mtime_ns != row["mtime_ns"]
    ):
        with path.open("rb") as f:
            if hashlib.file_digest(f, "sha256").hexdigest() != row["sha"]:
                raise ValueError("PDF differs from verified source.")
    return dict(row, file_path=str(path))


# Resolve superseded decisions once for field, item and schedule lookups.
OPEN_BY_ITEM = """
    SELECT DISTINCT a.page_id AS owner_page, a.row_key AS owner_row, o.event, o.label, o.reason
    FROM related_open a JOIN checks f ON f.event=a.open_event
    JOIN current_checks o ON o.page_id=f.page_id AND o.sha=f.sha
        AND o.row_key=f.row_key AND o.scope=f.scope AND o.field=f.field
    WHERE o.status='open'
"""


def append(root, db, fact, page, *, expected):
    if fact["sha"] != page["sha"] or fact["page_id"] != page["page_id"]:
        raise ValueError("Review hash/page mismatch.")
    box = fact["box"]
    is_rect = (
        len(box) == 4
        and all(isinstance(x, (int, float)) and math.isfinite(x) for x in box)
        and (
            0 <= box[0] < box[2] <= page["width"]
            and 0 <= box[1] < box[3] <= page["height"]
        )
    )
    is_poly = (
        len(box) >= 6
        and len(box) % 2 == 0
        and all(isinstance(x, (int, float)) and math.isfinite(x) for x in box)
        and all(0 <= box[i] <= page["width"] for i in range(0, len(box), 2))
        and all(0 <= box[i] <= page["height"] for i in range(1, len(box), 2))
        and min(box[0::2]) < max(box[0::2])
        and min(box[1::2]) < max(box[1::2])
    )
    if not (is_rect or is_poly):
        raise ValueError("Invalid displayed-page source rectangle or polygon.")
    for key in ("scope", "row_key", "label", "field", "method", "reason"):
        if not isinstance(fact.get(key), str) or not fact[key].strip():
            raise ValueError("Missing " + key)
    key = (fact["page_id"], fact["sha"], fact["scope"], fact["row_key"], fact["field"])
    old = db.execute(
        "select event,status,reading_json from checks where page_id=? and sha=? and scope=? and row_key=? and field=? order by event desc limit 1",
        key,
    ).fetchone()
    actual = old["event"] if old else None
    if expected != actual:
        raise ValueError("Another review exists; read its history before appending.")
    record = fact.get("record_id")
    base = {}
    if record:
        orig = baseline(root, page["trade"], page["page_id"]).get(record)
        if orig is None:
            raise ValueError("Unknown intake record: " + record)
        base = orig["fields"]
        if fact["field"] == "source_text":
            base = dict(base, source_text=orig["text"])
    present = fact["field"] in base
    original = base.get(fact["field"])
    decision = fact["status"]
    if decision not in {"confirmed", "corrected", "added", "open"}:
        raise ValueError("Invalid status")
    if not old and decision in {"confirmed", "corrected"} and not present:
        raise ValueError("Named intake field missing.")
    if not old and decision == "added" and present:
        raise ValueError("Named intake field already exists.")
    if fact.get("image"):
        img = within(root / "Verification", root / "Verification" / fact["image"])
        if not img.is_file():
            raise ValueError(
                "Evidence image must already exist in the verification folder."
            )

    def normalized(value):
        if isinstance(value, str):
            return " ".join(value.split())
        if isinstance(value, list):
            return [normalized(v) for v in value]
        return value

    comparison = json.loads(old["reading_json"]) if old else original
    if decision == "confirmed" and normalized(comparison) != normalized(
        fact["reading"]
    ):
        raise ValueError("A different reading must be recorded as a correction.")
    if old and decision == "added":
        raise ValueError("Use confirmed, corrected or open for an existing field.")
    if decision == "open" and not fact["reason"].strip():
        raise ValueError("A concrete uncertainty is required.")
    vals = (
        *key[:4],
        fact["label"],
        key[4],
        record,
        j([round(x, 3) for x in box]),
        int(present),
        j(original),
        j(fact["reading"]),
        decision,
        fact["method"],
        fact["reason"],
        datetime.now(timezone.utc).isoformat(timespec="seconds"),
        actual,
        fact.get("image"),
    )
    return db.execute(
        "insert into checks(page_id,sha,scope,row_key,label,field,record_id,box,original_present,original_json,reading_json,status,method,reason,checked_at,prior_event,image) values("
        + ",".join("?" for _ in vals)
        + ")",
        vals,
    ).lastrowid
