"""Refresh the page map from the local PDFs and preserve every verification event."""

from contextlib import closing
import json
from pathlib import Path
import re
import sqlite3

from pdf_api import fitz
from filelock import FileLock

from common import file_hash, within
from intake_catalog import rows
from reporting import publish_log

HEADER = re.compile(
    r"(?:\b(?:notes?|schedule|legend|abbreviations|summary)\s*[:.]?$|^table\s+\d+)",
    re.I,
)


def refresh_map(root):
    folder = within(root, root / "Verification")
    folder.mkdir(exist_ok=True)
    with (
        FileLock(str(folder / ".map.lock"), timeout=30),
        closing(sqlite3.connect(folder / "verified.sqlite", timeout=30)) as db,
    ):
        db.row_factory = sqlite3.Row
        db.execute("PRAGMA foreign_keys=ON")
        if not db.execute("select 1 from sqlite_master where type='table'").fetchone():
            db.executescript(
                "BEGIN;\n"
                + Path(__file__).with_name("schema.sql").read_text(encoding="utf-8")
                + "COMMIT;"
            )
        with db:
            db.execute("BEGIN IMMEDIATE")
            sheets = rows(root / "register/sheets.jsonl")
            by_set = {}
            for sheet in sheets:
                by_set.setdefault(sheet["set_id"], []).append(sheet)
            old_ids = {r[0] for r in db.execute("select page_id from pages")}
            if not old_ids.issubset({s["page_id"] for s in sheets}):
                raise ValueError(
                    "The register dropped mapped pages. Preserve old issues and register new page IDs."
                )
            packages = rows(root / "register/sets.jsonl")
            if set(by_set) != {p["set_id"] for p in packages}:
                raise ValueError("Sheet and package inventories disagree.")
            for pkg in packages:
                source = (root / pkg["local_pdf"]).resolve()
                sha = file_hash(source)
                if sha != pkg["sha256"]:
                    raise ValueError(
                        f"Source changed: {pkg['set_id']}. Register its revision separately."
                    )
                st = source.stat()
                db.execute(
                    "insert into sources values(?,?,?,?) on conflict(sha) do update set file_path=excluded.file_path, bytes=excluded.bytes,mtime_ns=excluded.mtime_ns",
                    (sha, str(source), st.st_size, st.st_mtime_ns),
                )
                with fitz.open(source) as pdf:
                    group = by_set[pkg["set_id"]]
                    if (
                        sorted(s["page"] for s in group) != list(range(1, len(pdf) + 1))
                        or len(pdf) != pkg["pages"]
                    ):
                        raise ValueError(
                            "Physical page inventory differs from the PDF."
                        )
                    for sheet in group:
                        pid = sheet["page_id"]
                        previous = db.execute(
                            "select sha,set_id,pdf_page from pages where page_id=?",
                            (pid,),
                        ).fetchone()
                        if previous and tuple(previous) != (
                            sha,
                            pkg["set_id"],
                            sheet["page"],
                        ):
                            raise ValueError(
                                "Source identity changed for "
                                + pid
                                + ". Register a new issue instead."
                            )
                        pg = pdf[sheet["page"] - 1]
                        if (pg.rect.width, pg.rect.height) != (
                            sheet["width_pt"],
                            sheet["height_pt"],
                        ):
                            raise ValueError("Registered dimensions differ for " + pid)
                        # Use the coordinator's imported coverage for the receipt disposition.
                        state, gaps = "pending", "[]"
                        catalog = within(root, root / "project.sqlite")
                        if catalog.is_file():
                            with closing(
                                sqlite3.connect(catalog.as_uri() + "?mode=ro", uri=True)
                            ) as intake:
                                row = intake.execute(
                                    "select s.disposition,c.gaps_json from coverage c join sheets s using(page_id) where c.page_id=?",
                                    (pid,),
                                ).fetchone()
                                if row:
                                    state, gaps = row
                        db.execute(
                            "insert into pages values(?,?,?,?,?,?,?,?,?,?,?) on conflict(page_id) do update set trade=excluded.trade,sheet=excluded.sheet,title=excluded.title,disposition=excluded.disposition,gaps=excluded.gaps",
                            (
                                pid,
                                sheet["assigned_trade"],
                                pkg["set_id"],
                                sheet["sheet"],
                                sheet["page"],
                                sheet["title"],
                                sha,
                                pg.rect.width,
                                pg.rect.height,
                                state,
                                gaps,
                            ),
                        )
                        db.execute(
                            "delete from blocks where page_id=? and origin like 'DrawingDesk:%'",
                            (pid,),
                        )

                        def block(heading, box, basis, key=None):
                            db.execute(
                                "insert into blocks(page_id,heading,box,origin,source_key) values(?,?,?,?,?)",
                                (
                                    pid,
                                    heading,
                                    json.dumps(list(box)),
                                    "DrawingDesk:" + basis,
                                    key,
                                ),
                            )

                        block(sheet["title"], pg.rect, "physical page")
                        regions = within(
                            root,
                            root
                            / "packets"
                            / sheet["assigned_trade"]
                            / "pages"
                            / pid
                            / "regions.jsonl",
                        )
                        if regions.exists():
                            for region in rows(regions):
                                block(
                                    region["heading"],
                                    region["box"],
                                    "mapped region",
                                    region["region_id"],
                                )
                        for item in pg.get_text(
                            "dict",
                            flags=fitz.TEXTFLAGS_DICT & ~fitz.TEXT_PRESERVE_IMAGES,
                        )["blocks"]:
                            for line in item.get("lines", []):
                                text = "".join(s["text"] for s in line["spans"]).strip()
                                if len(text) <= 80 and HEADER.search(text):
                                    block(
                                        text,
                                        fitz.Rect(line["bbox"]) * pg.rotation_matrix,
                                        "possible heading",
                                    )
            count = db.execute("select count(*) from pages").fetchone()[0]
        publish_log(db, folder)
    return f"Mapped {count} physical pages. Verification history preserved."
