"""Recover per-trade work from disk and reconcile it at the coordinator."""

import contextlib
import json
import os
import sqlite3
import tempfile
from collections import Counter
from datetime import UTC, datetime
from pathlib import Path

from filelock import FileLock

from common import file_hash, load, safe_local, signature, within
from intake_catalog import read_ready, rebuild, rows


def write_atomic(root, path, text):
    path = within(root, path)
    with tempfile.NamedTemporaryFile(
        dir=path.parent, mode="w", encoding="utf-8", delete=False
    ) as f:
        f.write(text)
    os.replace(f.name, path)


def register(root):
    sheets = rows(within(root, root / "register/sheets.jsonl"))
    sets = rows(within(root, root / "register/sets.jsonl"))
    return {s["page_id"]: s for s in sheets}, {s["set_id"]: s for s in sets}


def checkpoint(folder):
    result = {}
    for name, key in (("regions", "region_id"), ("records", "record_id")):
        path = within(folder, folder / (name + ".jsonl"))
        if not path.is_file():
            continue
        count = 0
        last = None
        error = None
        with path.open("rb") as f:
            for num, line in enumerate(f, 1):
                if not line.strip():
                    continue
                try:
                    item = json.loads(line.decode("utf-8-sig"))
                    last_id = item[key]
                    if not isinstance(last_id, str):
                        raise TypeError("non-text ID")
                except (ValueError, KeyError, TypeError) as exc:
                    error = f"Inspect line {num}: {exc}"
                    break
                last = last_id
                count += 1
        result[name] = {"readable_lines": count, "last_id": last, "error": error}
    return result


def trade_state(root, trade, sheets, sets, collect=None):
    expected = {k: v for k, v in sheets.items() if v["assigned_trade"] == trade}
    if not expected:
        raise ValueError(
            f"Unknown trade {trade!r}. Available: "
            + ", ".join(sorted({s["assigned_trade"] for s in sheets.values()}))
        )
    packet = within(root, root / "packets" / trade)
    manifest = rows(within(packet, packet / "assignment.jsonl"))
    ids = [a["page_id"] for a in manifest]
    if set(ids) != set(expected) or len(ids) != len(expected):
        raise ValueError(f"Ownership mismatch in {trade} assignment")
    pages = []
    problems = []
    page_root = within(packet, packet / "pages")
    if page_root.is_dir():
        problems = [
            f"Unassigned page folder: {p.name}"
            for p in page_root.iterdir()
            if p.is_dir() and not p.name.startswith(".") and p.name not in expected
        ]
    for a in manifest:
        key = a["page_id"]
        s = expected[key]
        source = sets[s["set_id"]]
        if (
            any(
                a[k] != s[k]
                for k in ("assigned_trade", "set_id", "page", "sheet", "title")
            )
            or a["source_sha256"] != source["sha256"]
        ):
            raise ValueError(f"Stale or wrong assignment for {key}")
        folder = within(packet, page_root / key)
        info = {
            "id": key,
            "sheet": s["sheet"],
            "page": s["page"],
            "title": s["title"],
            "set": s["set_id"],
            "state": "pending",
        }
        if (folder / "ready.json").is_file():
            try:
                data = read_ready(root, folder, s, source["sha256"])
                receipt, _, records = data
                info.update(
                    state="partial" if receipt["disposition"] == "partial" else "ready",
                    records=len(records),
                    gaps=receipt["gaps"],
                    stamp=signature(data),
                )
                if collect is not None:
                    collect.append(data)
            except (ValueError, KeyError, TypeError, IndexError, OSError) as exc:
                info.update(state="invalid", error=str(exc))
        elif folder.is_dir() and any(folder.iterdir()):
            info.update(state="interrupted", checkpoint=checkpoint(folder))
        pages.append(info)
    stamp = signature([manifest, pages, problems])
    hand = within(packet, packet / "handoff.json")
    md = within(packet, packet / "HANDOFF.md")
    handoff = "not submitted"
    if hand.is_file():
        try:
            sealed = load(hand)
            handoff = (
                "current"
                if (
                    sealed.get("trade") == trade
                    and sealed.get("stamp") == stamp
                    and sealed.get("pages") == {p["id"]: p["state"] for p in pages}
                    and md.is_file()
                    and sealed.get("notes_hash") == file_hash(md)
                )
                else "stale"
            )
        except (ValueError, AttributeError, OSError):
            handoff = "invalid"
    elif md.is_file():
        handoff = "narrative only"
    next_page = next((p for p in pages if p["state"] not in ("ready", "partial")), None)
    return {
        "trade": trade,
        "packet": str(packet),
        "assigned": len(pages),
        "counts": dict(Counter(p["state"] for p in pages)),
        "pages": pages,
        "next": next_page,
        "handoff": handoff,
        "stamp": stamp,
        "problems": problems,
    }


def describe(state):
    result = [
        f"{state['trade']} | {state['assigned']} assigned | "
        + ", ".join(f"{n} {k}" for k, n in state["counts"].items())
        + f" | handoff: {state['handoff']}"
    ]
    for p in state["pages"]:
        if p["state"] == "ready":
            result.append(
                f"Ready: {p['sheet']} · PDF p. {p['page']} · {p['id']} · {p['records']} records (reuse)"
            )
        elif p["state"] == "partial":
            result.append(f"Partial: {p['id']} · " + "; ".join(p["gaps"]))
        elif p["state"] == "invalid":
            result.append(f"Invalid receipt: {p['id']} · {p['error']}")
    result.extend(state["problems"])
    p = state["next"]
    if p:
        result.append(
            f"Next: {p['sheet']} · PDF p. {p['page']} · {p['title']} · {p['id']} · {p['state']}"
        )
        if p["state"] == "interrupted":
            result.append(
                "Continue the existing page. Inspect its saved files before appending; readable JSON lines are checkpoints, not accepted records."
            )
            for name, c in p["checkpoint"].items():
                result.append(
                    f"  {name}: {c['readable_lines']} readable lines; last ID {c['last_id']}; {c['error'] or 'no parse error'}"
                )
        if p["state"] == "invalid":
            result.append(
                "Inspect the receipt and page files; preserve usable records before repairing the packet."
            )
    else:
        result.append(
            "Next: submit the trade handoff."
            if state["handoff"] != "current"
            else "No pending pages; handoff matches disk."
        )
    return "\n".join(result)


def handoff(root, state):
    packet = Path(state["packet"])
    note = within(packet, packet / "HANDOFF.md")
    if not note.exists() or note.read_text(encoding="utf-8-sig").startswith(
        "<!-- drawings:generated-handoff -->"
    ):
        lines = [
            "<!-- drawings:generated-handoff -->",
            f"# {state['trade']} intake handoff",
            "",
            describe(state),
            "",
            "## Page dispositions",
            "",
        ]
        lines.extend(f"- {p['id']} · {p['state']}" for p in state["pages"])
        write_atomic(packet, note, "\n".join(lines) + "\n")
    receipt = {
        "trade": state["trade"],
        "stamp": state["stamp"],
        "notes_hash": file_hash(note),
        "pages": {p["id"]: p["state"] for p in state["pages"]},
        "created_utc": datetime.now(UTC).isoformat(),
    }
    write_atomic(
        packet,
        packet / "handoff.json",
        json.dumps(receipt, ensure_ascii=False, indent=2) + "\n",
    )
    return f"Saved {state['trade']} handoff for {state['assigned']} page dispositions."


def coordinate(root, sheets, sets, require_complete=False):
    # Import exactly the ready data inspected for this report. A packet published
    # after the scan will appear on the next reconciliation.
    target = within(root, root / "COORDINATOR STATUS.md")
    with FileLock(str(within(root, root / ".reconcile.lock")), timeout=15):
        packets = []
        states = []
        issues = []
        trades = sorted({s["assigned_trade"] for s in sheets.values()})
        for trade in trades:
            try:
                states.append(trade_state(root, trade, sheets, sets, packets))
            except (OSError, KeyError, TypeError, ValueError) as exc:
                issues.append(f"{trade}: {exc}")
        for assignment in (root / "packets").glob("*/assignment.jsonl"):
            if assignment.parent.name not in trades:
                issues.append("Unregistered trade: " + assignment.parent.name)
        for marker in (root / "packets").glob("*/pages/*/ready.json"):
            sheet = sheets.get(marker.parent.name)
            if sheet is None or marker.parents[2].name != sheet["assigned_trade"]:
                issues.append(
                    "Orphan or misrouted receipt: " + str(marker.relative_to(root))
                )
        for state in states:
            issues.extend(state["problems"])
            issues.extend(
                p["id"] + ": " + p["error"]
                for p in state["pages"]
                if p["state"] == "invalid"
            )
        output = [
            "# Coordinator intake status",
            "",
            datetime.now(UTC).isoformat() + " · local intake snapshot",
            "",
        ]
        opened = []
        if not issues:
            try:
                output.append(rebuild(root, packets))
                database = within(root, root / "project.sqlite")
                with contextlib.closing(
                    sqlite3.connect(database.as_uri() + "?mode=ro", uri=True)
                ) as db:
                    opened = db.execute(
                        "SELECT source_record,relation,target_key FROM links WHERE resolution='open' ORDER BY source_record,target_key"
                    ).fetchall()
            except (KeyError, ValueError, OSError, sqlite3.Error) as exc:
                issues.append("Import: " + str(exc))
        if issues:
            output += [
                "**Reconciliation incomplete.** Resolve these issues and rerun.",
                "",
                *["- " + i for i in issues],
            ]
        output += [
            "",
            "| Packet | Assigned | Ready | Partial | Interrupted | Pending | Invalid | Handoff |",
            "|---|---:|---:|---:|---:|---:|---:|---|",
        ]
        for state in states:
            c = state["counts"]
            output.append(
                "| "
                + " | ".join(
                    map(
                        str,
                        [
                            state["trade"],
                            state["assigned"],
                            *[
                                c.get(k, 0)
                                for k in (
                                    "ready",
                                    "partial",
                                    "interrupted",
                                    "pending",
                                    "invalid",
                                )
                            ],
                            state["handoff"],
                        ],
                    )
                )
                + " |"
            )
        outstanding = len(sheets) - len(packets)
        current = sum(state["handoff"] == "current" for state in states)
        output += [
            "",
            f"Page receipts: {len(packets)}/{len(sheets)} accepted. "
            f"Outstanding: {outstanding}. Current trade seals: {current}/{len(trades)}.",
        ]
        final_errors = []
        if require_complete and not issues:
            inventory = {
                (key, page)
                for key, source in sets.items()
                for page in range(1, source["pages"] + 1)
            }
            registered = {(s["set_id"], s["page"]) for s in sheets.values()}
            if (
                not inventory
                or registered != inventory
                or len(registered) != len(sheets)
            ):
                final_errors.append(
                    "Package page counts and the physical sheet register disagree."
                )
            if outstanding or current != len(trades):
                final_errors.append(
                    "Continue unfinished trades and refresh missing or stale seals."
                )
            expected = {
                receipt["page_id"]: (len(records), len(regions), receipt["disposition"])
                for receipt, regions, records in packets
            }
            with contextlib.closing(
                sqlite3.connect(database.as_uri() + "?mode=ro", uri=True)
            ) as db:
                actual = {
                    key: (nr, ng, disposition)
                    for key, nr, ng, disposition in db.execute(
                        "SELECT c.page_id, c.record_count, c.region_count, s.disposition "
                        "FROM coverage c JOIN sheets s ON s.page_id=c.page_id"
                    )
                }
                region_counts = dict(
                    db.execute("SELECT page_id, COUNT(*) FROM regions GROUP BY page_id")
                )
                record_counts = dict(
                    db.execute(
                        "SELECT g.page_id, COUNT(*) FROM records r JOIN regions g USING(region_id) GROUP BY g.page_id"
                    )
                )
                if actual != expected or any(
                    (record_counts.get(key, 0), region_counts.get(key, 0)) != counts[:2]
                    for key, counts in expected.items()
                ):
                    final_errors.append(
                        "Imported per-page counts or dispositions differ from receipts."
                    )
                if (
                    db.execute("PRAGMA integrity_check").fetchall() != [("ok",)]
                    or db.execute("PRAGMA foreign_key_check").fetchone()
                ):
                    final_errors.append("SQLite integrity or foreign-key check failed.")
            output += [
                "",
                "**Full-set verification "
                + ("incomplete.**" if final_errors else "passed.**"),
            ]
            output.extend("- " + message for message in final_errors)
        partial = sum(state["counts"].get("partial", 0) for state in states)
        output += [
            "",
            f"## Page details ({partial} documented partial, {outstanding} outstanding)",
            "",
        ]
        for state in states:
            pending = [p for p in state["pages"] if p["state"] != "ready"]
            if pending:
                output += (
                    ["### " + state["trade"], ""]
                    + [
                        f"- {p['id']} · {p['sheet']} · {p['state']}"
                        + (" · " + "; ".join(p["gaps"]) if p.get("gaps") else "")
                        for p in pending
                    ]
                    + [""]
                )
        absent = set(trades) - {s["trade"] for s in states}
        if absent:
            output += ["### Assignment state unavailable", ""] + [
                f"- {p['page_id']} · {p['sheet']} · {p['assigned_trade']}"
                for p in sheets.values()
                if p["assigned_trade"] in absent
            ]
        output += ["", "## Unresolved links", ""]
        output += (
            ["Unavailable for the current disk snapshot."]
            if issues
            else (
                [f"- {src} · {rel} · {key}" for src, rel, key in opened]
                or ["0 among imported records."]
            )
        )
        output += [
            "",
            "[Registered package and sheet-identity issues](register/issues.jsonl) remain separate from extracted cross-reference counts.",
        ]
        write_atomic(root, target, "\n".join(output) + "\n")
        if issues:
            raise ValueError(f"Reconciliation incomplete. See {target}")
        if final_errors:
            raise ValueError(
                "Full-set verification incomplete. " + " ".join(final_errors)
            )
        return f"{len(states)} trades · {len(packets)} receipts imported · {partial} documented partial · {outstanding} outstanding · {current}/{len(trades)} current seals · {len(opened)} open links. {target}"


def execute(args):
    root = safe_local(args.job)
    sheets, sets = register(root)
    if args.action == "coordinate":
        return coordinate(root, sheets, sets, require_complete=args.require_complete)
    state = trade_state(root, args.trade, sheets, sets)
    if args.action == "handoff":
        return handoff(root, state)
    return (
        json.dumps(state, ensure_ascii=False, indent=2)
        if args.json
        else describe(state)
    )
