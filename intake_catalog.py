"""Build a disposable SQLite lookup from registered PDFs and ready per-page JSONL packets."""

import argparse
import json
import os
import sqlite3
import tempfile
from pathlib import Path

from filelock import FileLock

from common import safe_local, within


def rows(path):
    return [
        json.loads(s)
        for s in path.read_text(encoding="utf-8-sig").splitlines()
        if s.strip()
    ]


def packed(value):
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"))


SCHEMA = """
PRAGMA foreign_keys=ON;
CREATE TABLE drawing_sets(set_id TEXT PRIMARY KEY,discipline TEXT,package TEXT,filename TEXT,source_path TEXT,sha256 TEXT,page_count INTEGER);
CREATE TABLE sheets(page_id TEXT PRIMARY KEY,set_id TEXT REFERENCES drawing_sets,pdf_page INTEGER,sheet_number TEXT,title TEXT,printed_date TEXT,width_pt REAL,height_pt REAL,rotation INTEGER,identity_basis TEXT,assigned_trade TEXT,disposition TEXT, UNIQUE(set_id,pdf_page));
CREATE INDEX sheet_lookup ON sheets(sheet_number,set_id);
CREATE TABLE regions(region_id TEXT PRIMARY KEY,page_id TEXT REFERENCES sheets,heading TEXT,box_json TEXT);
CREATE TABLE records(record_id TEXT PRIMARY KEY,region_id TEXT REFERENCES regions,kind TEXT,label TEXT,source_text TEXT,box_json TEXT,review_state TEXT);
CREATE INDEX record_lookup ON records(kind,label);
CREATE TABLE attributes(record_id TEXT REFERENCES records,field TEXT,value TEXT,PRIMARY KEY(record_id,field));
CREATE TABLE links(source_record TEXT REFERENCES records,relation TEXT,target_key TEXT,target_record TEXT REFERENCES records,target_region TEXT REFERENCES regions,target_page TEXT REFERENCES sheets,resolution TEXT);
CREATE TABLE coverage(page_id TEXT PRIMARY KEY REFERENCES sheets,record_count INTEGER,region_count INTEGER,gaps_json TEXT);
CREATE TABLE revision_candidates(later_page TEXT REFERENCES sheets,earlier_page TEXT REFERENCES sheets,match_basis TEXT,disposition TEXT);
CREATE TABLE register_issues(issue_id TEXT PRIMARY KEY,description TEXT,affected_pages_json TEXT);
CREATE VIRTUAL TABLE search_index USING fts5(record_id UNINDEXED,label,source_text);
CREATE VIEW citations AS SELECT r.record_id,r.kind,r.label,r.source_text,r.review_state,g.heading,s.page_id,s.sheet_number,s.pdf_page,s.set_id,d.filename,d.sha256,r.box_json FROM records r JOIN regions g USING(region_id) JOIN sheets s USING(page_id) JOIN drawing_sets d USING(set_id);
"""


def inside_box(values, outer):
    if len(values) != 4 or not (
        outer[0] <= values[0] < values[2] <= outer[2]
        and outer[1] <= values[1] < values[3] <= outer[3]
    ):
        raise ValueError(f"Invalid display rectangle {values} within {outer}")


def read_ready(root, folder, sheet, source_hash):
    """Read one sealed packet. Resume and import must agree about completion."""
    folder = within(root, folder)
    pid = sheet["page_id"]
    prefix = pid + "/"
    receipt = json.loads(
        within(folder, folder / "ready.json").read_text(encoding="utf-8-sig")
    )
    if (
        folder.name != pid
        or folder.parent.parent.name != sheet["assigned_trade"]
        or receipt["page_id"] != pid
        or receipt["source_sha256"] != source_hash
    ):
        raise ValueError(f"Packet identity mismatch: {pid}")
    regions = rows(within(folder, folder / "regions.jsonl"))
    records = rows(within(folder, folder / "records.jsonl"))
    if (len(regions), len(records)) != (
        receipt["region_count"],
        receipt["record_count"],
    ):
        raise ValueError(f"Incomplete packet {pid}")
    if any(type(receipt[k]) is not int for k in ("record_count", "region_count")):
        raise ValueError(f"Invalid record or region count in {pid}")
    gaps = receipt["gaps"]
    if not isinstance(gaps, list) or any(
        not isinstance(g, str) or not g.strip() for g in gaps
    ):
        raise ValueError(f"Invalid gaps in {pid}")
    status = receipt["disposition"]
    if status not in ("extracted_unverified", "partial") or (
        status == "partial" and not gaps
    ):
        raise ValueError(f"Invalid disposition or missing partial-page reason: {pid}")
    if not records and not gaps:
        raise ValueError(f"Empty page without a documented gap or exclusion: {pid}")
    local_regions = {}
    for r in regions:
        key = r["region_id"]
        if r["page_id"] != pid or not key.startswith(prefix) or key in local_regions:
            raise ValueError(f"Invalid or duplicate region {key}")
        inside_box(r["box"], [0, 0, sheet["width_pt"], sheet["height_pt"]])
        if not isinstance(r["heading"], str):
            raise TypeError(f"Invalid heading: {key}")
        local_regions[key] = r
    ids = set()
    for r in records:
        key = r["record_id"]
        parent = local_regions[r["region_id"]]
        if (
            not key.startswith(prefix)
            or r["status"] != "extracted_unverified"
            or key in ids
        ):
            raise ValueError(key)
        inside_box(r["box"], parent["box"])
        if not all(
            isinstance(r[k], str) for k in ("kind", "label", "text")
        ) or not isinstance(r["fields"], dict):
            raise ValueError(f"Invalid record: {key}")
        if not isinstance(r["targets"], list) or not all(
            isinstance(t, dict)
            and all(
                isinstance(t.get(k), str) and t[k].strip()
                for k in ("target", "relation")
            )
            for t in r["targets"]
        ):
            raise ValueError(f"Invalid links: {key}")
        ids.add(key)
    return receipt, regions, records


def rebuild(root, packets=None):
    root = safe_local(root)
    reg = root / "register"
    sets = rows(reg / "sets.jsonl")
    sheets = rows(reg / "sheets.jsonl")
    by_set = {r["set_id"]: r for r in sets}
    by_page = {r["page_id"]: r for r in sheets}
    target = within(root, root / "project.sqlite")
    with (
        FileLock(str(within(root, root / ".coordinator.lock")), timeout=15),
        tempfile.TemporaryDirectory(dir=root) as tmp,
    ):
        staged = Path(tmp) / "project.sqlite"
        db = sqlite3.connect(staged)
        try:
            db.executescript(SCHEMA)
            for r in sets:
                pages = sorted(s["page"] for s in sheets if s["set_id"] == r["set_id"])
                if pages != list(range(1, r["pages"] + 1)):
                    raise ValueError(f"Incomplete register for {r['set_id']}")
                db.execute(
                    "INSERT INTO drawing_sets VALUES(?,?,?,?,?,?,?)",
                    (
                        r["set_id"],
                        r["trade"],
                        r["package"],
                        r["filename"],
                        r["local_pdf"],
                        r["sha256"],
                        r["pages"],
                    ),
                )
            for s in sheets:
                db.execute(
                    "INSERT INTO sheets VALUES(?,?,?,?,?,?,?,?,?,?,?,?)",
                    (
                        s["page_id"],
                        s["set_id"],
                        s["page"],
                        s["sheet"],
                        s["title"],
                        s.get("printed_date"),
                        s["width_pt"],
                        s["height_pt"],
                        s["rotation"],
                        s["identity_basis"],
                        s["assigned_trade"],
                        "logged",
                    ),
                )
            for r in rows(reg / "revision_candidates.jsonl"):
                db.execute(
                    "INSERT INTO revision_candidates VALUES(?,?,?,?)",
                    (
                        r["later_page"],
                        r["earlier_page"],
                        r["match_basis"],
                        r["disposition"],
                    ),
                )
            for r in rows(reg / "issues.jsonl"):
                db.execute(
                    "INSERT INTO register_issues VALUES(?,?,?)",
                    (r["issue_id"], r["description"], packed(r["pages"])),
                )
            links = []
            record_ids = set()
            region_ids = set()
            if packets is None:

                def on_disk():
                    for ready in sorted(
                        (root / "packets").glob("*/pages/*/ready.json")
                    ):
                        s = by_page[ready.parent.name]
                        yield read_ready(
                            root, ready.parent, s, by_set[s["set_id"]]["sha256"]
                        )

                packets = on_disk()
            for receipt, regions, records in packets:
                pid = receipt["page_id"]
                status = receipt["disposition"]
                local_regions = {}
                for r in regions:
                    key = r["region_id"]
                    local_regions[key] = r
                    db.execute(
                        "INSERT INTO regions VALUES(?,?,?,?)",
                        (key, pid, r["heading"], packed(r["box"])),
                    )
                for r in records:
                    rid = r["record_id"]
                    parent = local_regions[r["region_id"]]
                    db.execute(
                        "INSERT INTO records VALUES(?,?,?,?,?,?,?)",
                        (
                            rid,
                            parent["region_id"],
                            r["kind"],
                            r["label"],
                            r["text"],
                            packed(r["box"]),
                            r["status"],
                        ),
                    )
                    db.executemany(
                        "INSERT INTO attributes VALUES(?,?,?)",
                        [
                            (
                                rid,
                                k,
                                None
                                if v is None
                                else v
                                if isinstance(v, str)
                                else packed(v),
                            )
                            for k, v in r["fields"].items()
                        ],
                    )
                    links.extend(
                        (rid, t["relation"], t["target"]) for t in r["targets"]
                    )
                    db.execute(
                        "INSERT INTO search_index VALUES(?,?,?)",
                        (rid, r["label"], r["text"]),
                    )
                    record_ids.add(rid)
                region_ids.update(local_regions)
                db.execute(
                    "INSERT INTO coverage VALUES(?,?,?,?)",
                    (pid, len(records), len(regions), packed(receipt["gaps"])),
                )
                db.execute(
                    "UPDATE sheets SET disposition=? WHERE page_id=?", (status, pid)
                )
            for a, rel, key in links:
                rr = key if key in record_ids else None
                rg = key if key in region_ids else None
                pg = key if key in by_page else None
                db.execute(
                    "INSERT INTO links VALUES(?,?,?,?,?,?,?)",
                    (a, rel, key, rr, rg, pg, "resolved" if rr or rg or pg else "open"),
                )
            db.commit()
            if (
                db.execute("PRAGMA integrity_check").fetchone()[0] != "ok"
                or db.execute("PRAGMA foreign_key_check").fetchone()
            ):
                raise ValueError("Database integrity failure")
            total = db.execute("SELECT count(*) FROM records").fetchone()[0]
        finally:
            db.close()
        os.replace(staged, target)
    return f"{len(sets)} packages, {len(sheets)} pages, {total} records. {target}"


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path)
    print(rebuild(parser.parse_args().root))
