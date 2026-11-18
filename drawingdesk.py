"""DrawingDesk command line for local drawing intake and verified question answering."""

from datetime import datetime, timezone
import argparse
from contextlib import closing
import hashlib
import json
from pathlib import Path

import fitz

from acceptance import check
from common import canonical, load, safe_local, within
from intake_workflow import execute, write_atomic
from ledger import append, connect, source_current
from mapping import refresh_map
from reporting import publish_log
from workspace import finish_page, initialize, jobs, link, prepare, resolve_job


def output(value):
    print(json.dumps(value, ensure_ascii=False))


def query(root, args):
    with closing(connect(root)) as db:
        pattern = "%" + args.text + "%"
        if args.action == "map":
            sql = """select p.page_id,p.sheet,p.pdf_page,p.sha,b.heading,b.box,b.origin,b.source_key
                     from pages p join blocks b using(page_id)
                     where (p.sheet like ? or p.page_id like ? or b.heading like ?)"""
            bindings = [pattern] * 3
        else:
            table = "checks" if args.action == "history" else "current_checks"
            sql = f"""select c.*,p.sheet as printed_sheet,p.pdf_page as physical_page
                      from {table} c join pages p on p.page_id=c.page_id
                      where (c.row_key like ? or c.label like ? or c.scope like ?
                             or c.record_id like ? or c.reading_json like ?)"""
            bindings = [pattern] * 5
            for field, value in [("row_key", args.row), ("field", args.field)]:
                if value is not None:
                    sql += f" and c.{field}=?"
                    bindings.append(value)
        if args.page:
            sql += " and p.page_id=?"
            bindings.append(args.page)
        sql += (
            " order by "
            + (
                "p.page_id,b.id"
                if args.action == "map"
                else "p.page_id,c.row_key,c.field,c.event"
            )
            + " limit ?"
        )
        bindings.append(args.limit)
        checked = set()
        for row in db.execute(sql, bindings):
            if args.action != "history" and row["page_id"] not in checked:
                source_current(root, db, row["page_id"])
                checked.add(row["page_id"])
            result = dict(row)
            if args.action == "lookup":
                result["related_open"] = [
                    dict(r)
                    for r in db.execute(
                        """select o.label,o.reason from related_open a join checks f on f.event=a.open_event
                       join current_checks o on o.page_id=f.page_id and o.sha=f.sha and o.row_key=f.row_key
                       and o.scope=f.scope and o.field=f.field
                       where a.page_id=? and a.row_key=? and o.status='open'""",
                        (row["page_id"], row["row_key"]),
                    )
                ]
            output(result)


def crop(root, args):
    with closing(connect(root)) as db:
        page = source_current(root, db, args.page)
    x, y, X, Y = args.box
    if not (
        0 <= x < X <= page["width"]
        and 0 <= y < Y <= page["height"]
        and 0 < args.scale <= 6
    ):
        raise ValueError("Crop rectangle or scale is outside the source page.")
    directory = within(root, root / "Verification/evidence")
    directory.mkdir(exist_ok=True)
    key = hashlib.sha256(
        canonical([page["sha"], page["pdf_page"], args.box, args.scale]).encode()
    ).hexdigest()[:20]
    dest = within(directory, directory / (args.page + "-" + key + ".png"))
    with fitz.open(page["file_path"]) as pdf:
        pdf[page["pdf_page"] - 1].get_pixmap(
            clip=fitz.Rect(args.box), matrix=fitz.Matrix(args.scale, args.scale)
        ).save(dest)
    print(dest)


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__)
    commands = ap.add_subparsers(dest="action", required=True)
    for name in (
        "init",
        "link",
        "find",
        "prepare",
        "finish-page",
        "resume",
        "handoff",
        "coordinate",
        "index",
        "check",
        "lookup",
        "map",
        "history",
        "record",
        "crop",
        "changes",
    ):
        cmd = commands.add_parser(name)
        if name != "find":
            cmd.add_argument(
                "--job",
                required=name in ("init", "link"),
                default=".",
                help="Local intake folder or exact registered job name",
            )
        if name in ("link", "init"):
            cmd.add_argument("--name", required=True)
        if name == "init":
            cmd.add_argument("--manifest", type=Path, required=True)
        if name == "find" or name in ("lookup", "map", "history"):
            cmd.add_argument("text", nargs="?", default="")
        if name in ("prepare", "finish-page", "crop"):
            cmd.add_argument("--page", required=True)
        if name == "finish-page":
            cmd.add_argument(
                "--gap",
                action="append",
                default=[],
                help="Concrete missing sheet or unreadable source region",
            )
        if name in ("resume", "handoff"):
            cmd.add_argument("trade")
        if name == "resume":
            cmd.add_argument("--json", action="store_true")
        if name == "coordinate":
            cmd.add_argument("--require-complete", action="store_true")
        if name in ("lookup", "map", "history"):
            cmd.add_argument("--page")
            cmd.add_argument("--limit", type=int, default=40)
        if name in ("lookup", "history"):
            cmd.add_argument("--row")
            cmd.add_argument("--field")
        if name == "check":
            cmd.add_argument("--plan", type=Path, required=True)
        if name == "record":
            cmd.add_argument("fact", type=Path)
        if name == "crop":
            cmd.add_argument("--box", nargs=4, type=float, required=True)
            cmd.add_argument("--scale", type=float, default=2)
    args = ap.parse_args(argv)
    if args.action == "find":
        for name, path in sorted(jobs().items()):
            if args.text.casefold() in name.casefold():
                output(dict(name=name, intake=path))
        return
    if args.action == "init":
        print(initialize(safe_local(args.job), args.manifest, args.name))
        return
    root = resolve_job(args.job)
    if args.action == "link":
        link(args.name, root)
        print(f"{args.name}: {root}")
    elif args.action in ("resume", "handoff", "coordinate"):
        args.job = root
        print(execute(args))
    elif args.action == "prepare":
        print(prepare(root, args.page))
    elif args.action == "finish-page":
        print(finish_page(root, args.page, args.gap))
    elif args.action == "check":
        report = within(root, root / "DRAWINGDESK STATUS.md")
        header = (
            "# DrawingDesk acceptance\n\n"
            + datetime.now(timezone.utc).isoformat()
            + "\n\n"
        )
        try:
            result = check(root, args.plan)
        except (ValueError, KeyError, OSError) as error:
            write_atomic(root, report, header + "Incomplete. " + str(error) + "\n")
            raise
        write_atomic(
            root,
            report,
            header
            + "Passed for the registered sources and supplied review plan.\n\n"
            + result
            + "\n",
        )
        print(result)
    elif args.action == "index":
        print(refresh_map(root))
    elif args.action in ("map", "lookup", "history"):
        query(root, args)
    elif args.action == "crop":
        crop(root, args)
    elif args.action == "record":
        fact = load(args.fact)
        with closing(connect(root, write=True)) as db, db:
            db.execute("BEGIN IMMEDIATE")
            page = source_current(root, db, fact["page_id"])
            event = append(root, db, fact, page, expected=fact["prior_event"])
            links = fact.get("applies_to", [])
            if not isinstance(links, list) or any(
                not isinstance(key, str) or not key.strip() for key in links
            ):
                raise ValueError("applies_to must contain stable row keys.")
            if links and fact["status"] != "open":
                raise ValueError("Use applies_to on the open question.")
            for key in set(links):
                db.execute(
                    "insert into related_open values(?,?,?)",
                    (fact["page_id"], key, event),
                )
            db.commit()
            publish_log(db, root / "Verification")
        print(event)
    else:
        with closing(connect(root, write=True)) as db, db:
            publish_log(db, root / "Verification")


if __name__ == "__main__":
    main()
