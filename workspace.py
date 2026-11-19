"""Create discoverable local intakes and prepare source-linked page drafts."""

from collections import defaultdict
import json
import os
from pathlib import Path
import re
import shutil
import sys
import tempfile

from pdf_api import fitz
from filelock import FileLock

from common import file_hash, load, safe_local, within, write_lines
from intake_catalog import inside_box, rows
from intake_workflow import write_atomic


def slug(value):
    if not isinstance(value, str) or not re.fullmatch(r"[a-z0-9][a-z0-9_-]*", value):
        raise ValueError(
            "Package IDs and trade names use lowercase letters, digits, underscores or hyphens."
        )
    return value


def directory_file():
    return safe_local(
        os.environ.get(
            "DRAWINGDESK_CATALOG", Path.home() / ".drawingdesk" / "jobs.json"
        )
    )


def jobs():
    path = directory_file()
    return load(path) if path.is_file() else {}


def link(name, root):
    root = safe_local(root)
    if not (root / "register" / "sheets.jsonl").is_file():
        raise ValueError("Select the intake directory containing the sheet register.")
    name = name.strip()
    if not name:
        raise ValueError("A job name is required.")
    path = directory_file()
    path.parent.mkdir(parents=True, exist_ok=True)
    with FileLock(str(path) + ".lock", timeout=15):
        directory = jobs()
        for alias, entry in directory.items():
            if alias.casefold() == name.casefold():
                if Path(entry) != root:
                    raise ValueError(
                        f"Name already points to {entry}. Use a distinct building or issue name."
                    )
                return
        directory[name] = str(root)
        write_atomic(path.parent, path, json.dumps(directory, indent=2) + "\n")


def resolve_job(value):
    for name, location in jobs().items():
        if name.casefold() == str(value).casefold():
            return safe_local(location)
    return safe_local(value)


def initialize(root, manifest_path, name):
    root = safe_local(root)
    if root.exists():
        raise ValueError(
            "Choose a new intake directory. Existing jobs can be registered with link."
        )
    manifest_path = Path(manifest_path).resolve()
    manifest = load(manifest_path)
    packages = manifest["packages"]
    if not packages or len({p["id"] for p in packages}) != len(packages):
        raise ValueError("Provide one or more distinctly named source packages.")
    for alias, location in jobs().items():
        if alias.casefold() == name.strip().casefold() and Path(location) != root:
            raise ValueError(f"Job name already belongs to {location}.")
    if not name.strip():
        raise ValueError("A job name is required.")
    root.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=root.parent) as scratch:
        stage = Path(scratch) / "intake"
        register = stage / "register"
        register.mkdir(parents=True)
        (stage / "sources").mkdir()
        sets, sheets = [], []
        assignments = defaultdict(list)
        for pack in packages:
            key, trade = slug(pack["id"]), slug(pack["trade"])
            origin = (manifest_path.parent / pack["pdf"]).resolve()
            relative = Path("sources") / (key + ".pdf")
            dest = stage / relative
            shutil.copyfile(origin, dest)
            fingerprint = file_hash(dest)
            with fitz.open(dest) as doc:
                entries = pack["sheets"]
                if not doc.is_pdf or not len(doc) or len(entries) != len(doc):
                    raise ValueError(
                        f"{key}: supply one sheet/title entry per physical PDF page."
                    )
                sets.append(
                    dict(
                        set_id=key,
                        trade=trade,
                        package=pack["issue"],
                        filename=origin.name,
                        local_pdf=relative.as_posix(),
                        sha256=fingerprint,
                        pages=len(doc),
                    )
                )
                for number, (p, entry) in enumerate(zip(doc, entries), 1):
                    owner = slug(entry.get("trade", trade))
                    if not entry["sheet"].strip() or not entry["title"].strip():
                        raise ValueError(
                            "Supply the printed identity or explicitly document an unreadable title."
                        )
                    item = dict(
                        page_id=f"{key}-p{number:03}",
                        set_id=key,
                        page=number,
                        sheet=entry["sheet"],
                        title=entry["title"],
                        assigned_trade=owner,
                        width_pt=p.rect.width,
                        height_pt=p.rect.height,
                        rotation=p.rotation,
                        printed_date=entry.get("printed_date"),
                        identity_basis=entry.get(
                            "identity_basis", "registration manifest"
                        ),
                    )
                    sheets.append(item)
                    assignments[owner].append(dict(item, source_sha256=fingerprint))
        for f, records in [
            ("sets", sets),
            ("sheets", sheets),
            ("issues", []),
            ("revision_candidates", []),
        ]:
            write_lines(register / (f + ".jsonl"), records)
        for trade, group in assignments.items():
            folder = stage / "packets" / trade
            folder.mkdir(parents=True)
            write_lines(folder / "assignment.jsonl", group)
        shutil.copyfile(Path(__file__).with_name("SOP.md"), stage / "SOP.md")
        (stage / "START HERE.md").write_text(
            f"# {name}\n\nFollow [DrawingDesk SOP](SOP.md). The register has {len(sheets)} physical pages. "
            "Resume the assigned packets, check require-complete, then index and verify the high-use tables. "
            "For questions, look up the verified field first. Save new source checks before answering.\n",
            encoding="utf-8",
        )
        engine = Path(__file__).resolve().with_name("drawingdesk.py")
        (stage / "AGENTS.md").write_text(
            "# Drawing intake\n\nRead [START HERE.md](<START HERE.md>) and follow the [local SOP](SOP.md). "
            "For an existing drawing question, query verified readings first. "
            "The local installation at registration used these paths:\n\n"
            f"- Python: `{sys.executable}`\n- CLI: `{engine}`\n"
            "If the checkout moved, run its setup and use the CLI path printed there.\n",
            encoding="utf-8",
        )
        if os.name == "nt":
            # Quote paths, preserve literal percent signs and keep the job relative to this launcher.
            executable = sys.executable.replace("%", "%%")
            cli = str(engine).replace("%", "%%")
            (stage / "Search drawings.cmd").write_text(
                '@echo off\n@chcp 65001 >nul\nsetlocal DisableDelayedExpansion\npushd "%~dp0" || exit /b 1\n'
                f'"{executable}" -B -X utf8 "{cli}" browse --job "."\n'
                "if errorlevel 1 pause\npopd\n",
                encoding="utf-8",
            )
        stage.rename(root)
    link(name, root)
    return (
        f"{name}: registered {len(sheets)} physical pages across {len(sets)} packages."
    )


def prepare(root, page_id):
    sheets = {s["page_id"]: s for s in rows(root / "register/sheets.jsonl")}
    sheet = sheets[page_id]
    source = next(
        s for s in rows(root / "register/sets.jsonl") if s["set_id"] == sheet["set_id"]
    )
    pdf = root / source["local_pdf"]
    if file_hash(pdf) != source["sha256"]:
        raise ValueError("Source differs from its registered fingerprint.")
    folder = within(
        root, root / "packets" / sheet["assigned_trade"] / "pages" / page_id
    )
    folder.parent.mkdir(parents=True, exist_ok=True)
    if folder.exists():
        raise ValueError(
            "Page already has work. Use resume to inspect and preserve it."
        )
    with (
        tempfile.TemporaryDirectory(dir=folder.parent, prefix=".draft-") as temp,
        fitz.open(pdf) as doc,
    ):
        stage = Path(temp) / "page"
        stage.mkdir()
        pg = doc[sheet["page"] - 1]
        page_box = list(pg.rect)
        region_id = page_id + "/page"
        records = []

        def add(text, rect, kind):
            box = list(rect & pg.rect)
            if not text.strip() or box[0] >= box[2] or box[1] >= box[3]:
                return
            inside_box(box, page_box)
            records.append(
                dict(
                    record_id=f"{page_id}/r{len(records) + 1:05}",
                    region_id=region_id,
                    kind=kind,
                    label=text.strip()[:100],
                    text=text.strip(),
                    box=box,
                    fields={},
                    targets=[],
                    status="extracted_unverified",
                )
            )

        for block in pg.get_text(
            "dict", flags=fitz.TEXTFLAGS_DICT & ~fitz.TEXT_PRESERVE_IMAGES
        )["blocks"]:
            for line in block.get("lines", []):
                add(
                    "".join(s["text"] for s in line["spans"]),
                    fitz.Rect(line["bbox"]) * pg.rotation_matrix,
                    "source_annotation",
                )
        for annotation in pg.annots() or []:
            add(
                annotation.info.get("content") or "",
                annotation.rect * pg.rotation_matrix,
                "pdf_annotation",
            )
        pg.get_pixmap().save(stage / "page.png")
        write_lines(
            stage / "regions.jsonl",
            [
                dict(
                    page_id=page_id,
                    region_id=region_id,
                    heading="Physical page",
                    box=page_box,
                )
            ],
        )
        write_lines(stage / "records.jsonl", records)
        stage.rename(folder)
    return f"{page_id}: {len(records)} draft annotations. Review the source, regions, tables, links and gaps before sealing."


def finish_page(root, page_id, gaps):
    from intake_catalog import read_ready

    sheet = next(
        s for s in rows(root / "register/sheets.jsonl") if s["page_id"] == page_id
    )
    pkg = next(
        s for s in rows(root / "register/sets.jsonl") if s["set_id"] == sheet["set_id"]
    )
    if file_hash(root / pkg["local_pdf"]) != pkg["sha256"]:
        raise ValueError("Source fingerprint changed.")
    folder = within(
        root, root / "packets" / sheet["assigned_trade"] / "pages" / page_id
    )
    with FileLock(str(folder.parent / ("." + page_id + ".lock")), timeout=15):
        target = folder / "ready.json"
        if target.exists():
            raise ValueError(
                "A receipt already exists. Preserve existing work and stage a reviewed revision."
            )
        regs = rows(folder / "regions.jsonl")
        records = rows(folder / "records.jsonl")
        receipt = dict(
            page_id=page_id,
            source_sha256=pkg["sha256"],
            disposition="partial" if gaps else "extracted_unverified",
            gaps=gaps,
            region_count=len(regs),
            record_count=len(records),
        )
        # Validate a full private snapshot before publishing the receipt last.
        with tempfile.TemporaryDirectory(dir=root) as tmp:
            sandbox = Path(tmp)
            page = sandbox / "packets" / sheet["assigned_trade"] / "pages" / page_id
            page.mkdir(parents=True)
            write_lines(page / "regions.jsonl", regs)
            write_lines(page / "records.jsonl", records)
            (page / "ready.json").write_text(json.dumps(receipt), encoding="utf-8")
            read_ready(sandbox, page, sheet, pkg["sha256"])
        write_atomic(root, target, json.dumps(receipt, indent=2) + "\n")
    return f"{page_id}: {receipt['disposition']} ({len(records)} records)."
