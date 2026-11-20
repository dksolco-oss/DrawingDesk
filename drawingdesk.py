"""DrawingDesk command line for local drawing intake and verified question answering."""

from datetime import datetime, timezone
import argparse
from contextlib import closing
import hashlib
import json
from pathlib import Path

from pdf_api import fitz

from acceptance import check
from common import canonical, load, safe_local, within
from intake_workflow import execute, write_atomic
from ledger import OPEN_BY_ITEM, append, connect, source_current
from mapping import refresh_map
from model_routing import add_command as add_route_command, print_route
from reporting import publish_log
from relationships import RELATIONS, SCOPE as LINK_SCOPE, lookup_callouts, save_link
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
        found = False
        for row in db.execute(sql, bindings):
            found = True
            if args.action != "history" and row["page_id"] not in checked:
                source_current(root, db, row["page_id"])
                checked.add(row["page_id"])
            result = dict(row)
            if args.action == "lookup":
                result["related_open"] = [
                    dict(r)
                    for r in db.execute(
                        f"SELECT label,reason FROM ({OPEN_BY_ITEM}) WHERE owner_page=? AND owner_row=?",
                        (row["page_id"], row["row_key"]),
                    )
                ]
            output(result)
    # Keep verified hits fast. A text search with no verified hit can still locate
    # an extracted callout and show the missing relationship explicitly.
    if (
        not found
        and args.action in ("map", "lookup")
        and (args.text or getattr(args, "row", None))
    ):
        term = args.text or args.row
        for hit in lookup_callouts(
            root, term, page=args.page, limit=min(500, args.limit)
        ):
            output(hit)


def crop(root, args):
    with closing(connect(root)) as db:
        page = source_current(root, db, args.page)
    if args.polygon:
        poly = [float(c) for c in args.polygon]
        if len(poly) < 6 or len(poly) % 2 != 0:
            raise ValueError("Polygon requires at least 3 points (even coordinate list with len >= 6).")
        xs = poly[0::2]
        ys = poly[1::2]
        if not (
            all(0 <= x <= page["width"] for x in xs)
            and all(0 <= y <= page["height"] for y in ys)
            and min(xs) < max(xs)
            and min(ys) < max(ys)
            and 0 < args.scale <= 6
        ):
            raise ValueError("Crop polygon or scale is outside the source page.")
        min_x, max_x = min(xs), max(xs)
        min_y, max_y = min(ys), max(ys)
        margin = getattr(args, "margin", 0.05)
        margin_x = (max_x - min_x) * margin
        margin_y = (max_y - min_y) * margin
        box_x = max(0.0, min_x - margin_x)
        box_y = max(0.0, min_y - margin_y)
        box_X = min(float(page["width"]), max_x + margin_x)
        box_Y = min(float(page["height"]), max_y + margin_y)
        clip_box = [box_x, box_y, box_X, box_Y]
        canonical_target = ["polygon", poly, args.scale, margin]
    elif args.box:
        x, y, X, Y = args.box
        if not (
            0 <= x < X <= page["width"]
            and 0 <= y < Y <= page["height"]
            and 0 < args.scale <= 6
        ):
            raise ValueError("Crop rectangle or scale is outside the source page.")
        clip_box = args.box
        canonical_target = args.box
    else:
        raise ValueError("Either --box or --polygon must be provided.")

    directory = within(root, root / "Verification/evidence")
    directory.mkdir(exist_ok=True)
    key = hashlib.sha256(
        canonical([page["sha"], page["pdf_page"], canonical_target, args.scale]).encode()
    ).hexdigest()[:20]
    dest = within(directory, directory / (args.page + "-" + key + ".png"))
    with fitz.open(page["file_path"]) as pdf:
        pix = pdf[page["pdf_page"] - 1].get_pixmap(
            clip=fitz.Rect(clip_box), matrix=fitz.Matrix(args.scale, args.scale)
        )
        if args.polygon:
            from PIL import Image, ImageDraw
            img = Image.frombytes("RGB", [pix.width, pix.height], pix.samples)
            poly_pix = [
                ((poly[i] - clip_box[0]) * args.scale, (poly[i + 1] - clip_box[1]) * args.scale)
                for i in range(0, len(poly), 2)
            ]
            mask = Image.new("L", (pix.width, pix.height), 0)
            ImageDraw.Draw(mask).polygon(poly_pix, fill=255)
            white_bg = Image.new("RGB", (pix.width, pix.height), (255, 255, 255))
            result = Image.composite(img, white_bg, mask)
            result.save(dest, format="PNG")
        else:
            pix.save(dest)
    print(dest)


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__)
    commands = ap.add_subparsers(dest="action", required=True)
    add_route_command(commands)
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
        "item",
        "search",
        "browse",
        "callouts",
        "record-link",
        "schedule",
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
        if name == "find" or name in ("lookup", "map", "history", "callouts"):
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
        if name in ("lookup", "map", "history", "callouts"):
            cmd.add_argument("--page")
            cmd.add_argument("--limit", type=int, default=40)
        if name in ("lookup", "history"):
            cmd.add_argument("--row")
            cmd.add_argument("--field")
        if name == "check":
            cmd.add_argument("--plan", type=Path, required=True)
        if name in ("item", "search"):
            cmd.add_argument("--page", help="Physical page ID")
            cmd.add_argument("--issue", help="Package ID")
            cmd.add_argument("--trade", help="Trade name")
            cmd.add_argument("--scope", help="Exact reviewed table or subject")
            cmd.add_argument(
                "tag",
                help="Printed mark, item name, row key or record ID across trades",
            )
        if name == "search":
            cmd.add_argument("--limit", type=int, default=8)
        if name in ("item", "search"):
            cmd.add_argument(
                "--fields",
                nargs="+",
                default=[],
                help="Optional exact fields; open decisions are always included",
            )
        if name == "schedule":
            cmd.add_argument(
                "scope", help="Exact printed-table scope in the review ledger"
            )
            cmd.add_argument(
                "--by", required=True, help="Verified field used for grouping"
            )
            cmd.add_argument("--compare", nargs="*", default=[])
            cmd.add_argument("--page", help="Select a particular issue/page if needed")
            cmd.add_argument(
                "--plan",
                type=Path,
                help="Source-based row plan for intakes without a stored table census",
            )
        if name in ("callouts", "lookup", "map"):
            cmd.add_argument(
                "--relation",
                choices=RELATIONS,
                help="Check the association for mapped callouts",
            )
            cmd.add_argument("--record-id", help="Exact mapped callout ID")
        if name in ("record", "record-link"):
            cmd.add_argument("fact", type=Path)
        if name == "crop":
            cmd.add_argument("--box", nargs=4, type=float, default=None)
            cmd.add_argument("--polygon", nargs="+", type=float, default=None)
            cmd.add_argument("--scale", type=float, default=2)
            cmd.add_argument("--margin", type=float, default=0.05)
    args = ap.parse_args(argv)
    if args.action == "route":
        print_route(args)
        return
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
    elif args.action == "record-link":
        print(save_link(root, load(args.fact)))
    elif args.action == "callouts" or (
        args.action in ("lookup", "map") and (args.relation or args.record_id)
    ):
        if getattr(args, "row", None) or getattr(args, "field", None):
            raise ValueError(
                "Use --record-id and --relation for callout relationships."
            )
        for hit in lookup_callouts(
            root,
            args.text,
            page=args.page,
            record=args.record_id,
            relation=args.relation,
            limit=args.limit,
        ):
            output(hit)
    elif args.action in ("map", "lookup", "history"):
        query(root, args)
    elif args.action == "browse":
        from search_window import browse

        labels = jobs()
        title = next(
            (
                name
                for name, path in labels.items()
                if name.casefold() == str(args.job).casefold() or Path(path) == root
            ),
            root.name,
        )
        browse(root, title)
    elif args.action == "search":
        from item_search import search_response

        output(
            search_response(
                root,
                args.tag,
                page=args.page,
                trade=args.trade,
                issue=args.issue,
                scope=args.scope,
                limit=args.limit,
                fields=args.fields,
            )
        )
    elif args.action == "item":
        from item_lookup import item_lookup

        output(
            item_lookup(
                root,
                args.tag,
                args.fields,
                page=args.page,
                issue=args.issue,
                trade=args.trade,
                scope=args.scope,
            )
        )
    elif args.action == "schedule":
        from schedule_lookup import summarize

        output(summarize(root, args.scope, args.by, args.compare, args.page, args.plan))
    elif args.action == "crop":
        crop(root, args)
    elif args.action == "record":
        fact = load(args.fact)
        if fact.get("scope") == LINK_SCOPE:
            raise ValueError(
                "Use record-link to validate the source and target for this scope."
            )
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
