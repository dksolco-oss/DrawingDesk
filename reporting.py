"""Publish the latest review history in a readable form."""

from page_map import publish_map
import json, os, tempfile


def md(value):
    if value is None:
        return "∅"
    if isinstance(value, (dict, list)):
        value = json.dumps(value, ensure_ascii=False)
    return str(value).replace("|", "\\|").replace("\n", " ").replace("\r", " ")


def publish_log(db, base):
    db.execute("BEGIN IMMEDIATE")
    totals = dict(
        db.execute("select status,count(*) from current_checks group by status")
    )
    update = db.execute("select max(checked_at) from checks").fetchone()[0]
    out = [
        "# Drawing verification change log",
        "",
        f"Last recorded source check: {update}. The log retains prior readings when a fact is checked again. ∅ denotes a blank or null value. A printed dash is shown as `-`.",
        "",
        " | ".join(
            f"{totals.get(k, 0):,} {k}"
            for k in ("confirmed", "corrected", "added", "open")
        ),
        "",
        "## Corrections and subsequent updates",
        "",
        "| Source | Row · field | Previous reading | Saved reading | Reason |",
        "|---|---|---|---|---|",
    ]
    for r in db.execute(
        """select c.*,p.sheet,p.pdf_page,prev.reading_json before_update from corrections c join pages p using(page_id) left join checks prev on prev.event=c.prior_event order by c.event"""
    ):
        before = json.loads(r["before_update"] or r["original_json"])
        after = json.loads(r["reading_json"])
        out.append(
            "| "
            + " | ".join(
                map(
                    md,
                    [
                        f"{r['page_id']} · {r['sheet']} p. {r['pdf_page']} · event {r['event']}",
                        f"{r['label']} · {r['field']}",
                        before,
                        after,
                        r["reason"],
                    ],
                )
            )
            + " |"
        )
    out += [
        "",
        "## Added evidence",
        "",
        "| Source | Scope | Fields added |",
        "|---|---|---:|",
    ]
    for p, s, c in db.execute(
        "select page_id,scope,count(*) from current_checks where status='added' group by page_id,scope order by page_id,scope"
    ):
        out.append(f"| {p} | {s} | {c} |")
    out += [
        "",
        "## Open questions in the reviewed schedules",
        "",
        "| Sheet and physical page | Item | Missing decision |",
        "|---|---|---|",
    ]
    for p, n, label, reason in db.execute(
        "select sheet,pdf_page,label,reason from current_checks where status='open' order by page_id"
    ):
        out.append(f"| {p} p. {n} | {md(label)} | {md(reason)} |")
    out += [
        "",
        "All field-level confirmations, additions, corrections and unresolved readings are queryable in [verified.sqlite](verified.sqlite). Each event stores its issue fingerprint, displayed-page rectangle, method, date and any predecessor. [Page map](<Page map.html>) · [Review workflow](../SOP.md)",
    ]
    with tempfile.NamedTemporaryFile(
        "w", encoding="utf-8", dir=base, delete=False
    ) as f:
        f.write("\n".join(out) + "\n")
        tmp = f.name
    os.replace(tmp, base / "Change log.md")
    publish_map(db, base)
    db.commit()
