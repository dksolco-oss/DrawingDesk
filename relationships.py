"""On-demand callout relationship status over the intake and append-only review ledger."""

from contextlib import closing
import json

from common import within
from ledger import append, connect, source_current
from reporting import publish_log

SCOPE = "Callout relationships"
RELATIONS = ("item", "room", "schedule", "definition", "detail", "view")
# Broad annotations may contain printed callouts even when extraction never typed them.
KINDS = (
    "callout",
    "keynote_use",
    "equipment_tag",
    "pipe_callout",
    "door_mark",
    "window_mark",
    "ceiling_tag",
    "partition_tag",
    "member_or_type_mark",
    "panel_mark",
    "symbol_use",
    "finish_use",
    "detail_reference",
    "cross_reference",
    "elevation_datum",
    "datum",
    "source_annotation",
    "plan_annotation",
    "pdf_annotation",
    "detail_note",
    "diagram_label",
    "diagram_annotation",
    "luminaire_reference",
    "utility_connection",
    "drainage_structure",
    "utility_structure",
    "finish_observation",
    "symbol_layout",
)


def attach(root, db):
    db.execute(
        "ATTACH DATABASE ? AS intake",
        (within(root, root / "project.sqlite").as_uri() + "?mode=ro",),
    )


def anchor(db, key):
    if key.startswith("event:") and key[6:].isdigit():
        event = int(key[6:])
        row = db.execute(
            """SELECT page_id,sha,label,reading_json,box FROM current_checks
                          WHERE event=? AND status IN ('added','confirmed','corrected')""",
            (event,),
        ).fetchone()
        if row is None:
            raise ValueError(
                "Verified target event is missing, open or superseded: " + key
            )
        value = json.loads(row["reading_json"])
        return dict(
            id=key,
            page_id=row["page_id"],
            sha=row["sha"],
            label=value if isinstance(value, str) else row["label"],
            box=json.loads(row["box"]),
            reading=value,
        )
    row = db.execute(
        """SELECT record_id AS id,page_id,sha256 AS sha,label,box_json AS box
                        FROM intake.citations WHERE record_id=?""",
        (key,),
    ).fetchone()
    if row is None:
        row = db.execute(
            """SELECT g.region_id AS id,g.page_id,d.sha256 AS sha,g.heading AS label,g.box_json AS box
                            FROM intake.regions g JOIN intake.sheets s USING(page_id)
                            JOIN intake.drawing_sets d USING(set_id) WHERE g.region_id=?""",
            (key,),
        ).fetchone()
    if row is None:
        raise ValueError("Unknown mapped record or region: " + key)
    return {**dict(row), "box": json.loads(row["box"])}


def page_checker(root, db):
    checked = {}

    def current(pid, sha):
        if pid not in checked:
            checked[pid] = source_current(root, db, pid)
        if checked[pid]["sha"] != sha:
            raise ValueError(
                "Evidence and registered source fingerprints disagree for " + pid
            )
        return checked[pid]

    return current


def check_support(db, current, ids):
    for event in ids:
        r = db.execute(
            "SELECT page_id,sha,status FROM current_checks WHERE event=?", (event,)
        ).fetchone()
        if not r or r["status"] not in ("confirmed", "corrected", "added"):
            raise ValueError(f"Supporting event {event} is open or superseded.")
        current(r["page_id"], r["sha"])


def save_link(root, fact):
    """Store precisely one type of association for one physical callout."""
    with closing(connect(root, write=True)) as db, db:
        attach(root, db)
        db.execute("BEGIN IMMEDIATE")
        current = page_checker(root, db)
        src = anchor(db, fact["record_id"])
        if not db.execute(
            "SELECT 1 FROM intake.records WHERE record_id=?", (src["id"],)
        ).fetchone():
            raise ValueError("Choose the callout record as the source.")
        p = current(src["page_id"], fact["sha"])
        current(src["page_id"], src["sha"])
        relation = fact["relation"]
        outcome = fact["outcome"]
        if relation not in RELATIONS or outcome not in ("verified", "unclear"):
            raise ValueError("Unknown relationship or outcome.")
        targets = []
        seen = set()
        for ref in fact.get("targets", []):
            target = anchor(db, ref["id"])
            if target["id"] in seen or target["id"] == src["id"]:
                raise ValueError("Repeated target or self-link.")
            seen.add(target["id"])
            current(target["page_id"], ref["sha"])
            current(target["page_id"], target["sha"])
            targets.append(target)
        if (outcome == "verified") != bool(targets):
            raise ValueError(
                "Verified relationships require checked targets. Use an empty targets list for unclear."
            )
        support = fact.get("evidence_events", [])
        if not isinstance(support, list) or any(type(e) is not int for e in support):
            raise ValueError("Evidence events must be a list of event IDs.")
        check_support(db, current, support)
        if not fact.get("method", "").strip() or not fact.get("reason", "").strip():
            raise ValueError("Document the source check and its basis.")
        if len(fact["box"]) == 4:
            x, y, X, Y = fact["box"]
        else:
            xs, ys = fact["box"][0::2], fact["box"][1::2]
            x, y, X, Y = min(xs), min(ys), max(xs), max(ys)
        a, b, A, B = src["box"]
        if x > a + 0.01 or y > b + 0.01 or X < A - 0.01 or Y < B - 0.01:
            raise ValueError("Evidence rectangle must include the mapped callout.")
        reading = {"source": src, "targets": targets, "evidence_events": support}
        last = db.execute(
            """SELECT event,reading_json FROM current_checks WHERE page_id=? AND scope=?
                           AND row_key=? AND field=?""",
            (src["page_id"], SCOPE, src["id"], "relationship." + relation),
        ).fetchone()
        decision = (
            "open"
            if outcome == "unclear"
            else (
                "added"
                if not last
                else "confirmed"
                if json.loads(last["reading_json"]) == reading
                else "corrected"
            )
        )
        entry = dict(
            page_id=src["page_id"],
            sha=src["sha"],
            scope=SCOPE,
            row_key=src["id"],
            field="relationship." + relation,
            record_id=src["id"],
            label=src["label"],
            box=fact["box"],
            reading=reading,
            status=decision,
            method=fact["method"],
            reason=fact["reason"],
            image=fact.get("image"),
        )
        event = append(root, db, entry, p, expected=fact["prior_event"])
        db.commit()
        publish_log(db, root / "Verification")
    return event


def lookup_callouts(root, text="", *, page=None, record=None, relation=None, limit=40):
    if not (text or page or record) or not 1 <= limit <= 500:
        raise ValueError(
            "Supply a callout, a page, or an exact record and a limit from 1 to 500."
        )
    if relation is not None and relation not in RELATIONS:
        raise ValueError("Unknown relationship.")
    with closing(connect(root)) as db, db:
        attach(root, db)
        db.execute("BEGIN")
        current = page_checker(root, db)
        clauses = []
        params = []
        if record:
            clauses.append("c.record_id=?")
            params.append(record)
        else:
            clauses.append(
                "(c.kind IN (" + ",".join("?" for _ in KINDS) + ") OR EXISTS "
                "(SELECT 1 FROM intake.links l WHERE l.source_record=c.record_id "
                "AND c.kind NOT IN ('schedule_row','legend_entry','keynote_definition','general_note')))"
            )
            params.extend(KINDS)
            clauses.append(
                "lower(c.heading) NOT LIKE '%legend%' AND lower(c.heading) NOT LIKE '%title block%' "
                "AND lower(c.heading) NOT LIKE '%schedule%' AND c.kind<>'sheet_metadata'"
            )
        if page:
            clauses.append("c.page_id=?")
            params.append(page)
        if text:
            like = "%" + text + "%"
            clauses.append("""(c.label LIKE ? OR c.source_text LIKE ? OR c.record_id=? OR c.record_id IN (
                SELECT v.row_key FROM current_checks v,json_each(v.reading_json,'$.targets') t
                WHERE v.scope=?
                AND (json_extract(t.value,'$.id')=? OR json_extract(t.value,'$.label') LIKE ?)))""")
            params.extend([like, like, text, SCOPE, text, like])
        sql = (
            "SELECT c.* FROM intake.citations c WHERE "
            + " AND ".join(clauses)
            + " ORDER BY EXISTS (SELECT 1 FROM current_checks rr WHERE rr.scope=? AND rr.row_key=c.record_id AND (? IS NULL OR rr.field='relationship.'||?)) DESC, c.page_id,c.record_id LIMIT ?"
        )
        for c in db.execute(sql, params + [SCOPE, relation, relation, limit]):
            pid, rid = c["page_id"], c["record_id"]
            current(pid, c["sha256"])
            prior = db.execute(
                """SELECT event,field,status,reading_json,box,method,reason FROM current_checks
                    WHERE page_id=? AND scope=? AND row_key=? AND (? IS NULL OR field='relationship.'||?) ORDER BY field""",
                (pid, SCOPE, rid, relation, relation),
            ).fetchall()
            reviewed = []
            for v in prior:
                data = json.loads(v["reading_json"])
                state = "checked—unclear" if v["status"] == "open" else "verified"
                reason = v["reason"]
                try:
                    if anchor(db, rid) != data["source"]:
                        raise ValueError("Mapped source changed since the check.")
                    for saved in data["targets"]:
                        if anchor(db, saved["id"]) != saved:
                            raise ValueError("Mapped target changed since the check.")
                        current(saved["page_id"], saved["sha"])
                    check_support(db, current, data["evidence_events"])
                except (ValueError, OSError) as error:
                    state = "stale—recheck relationship"
                    reason = str(error)
                reviewed.append(
                    dict(
                        relation=v["field"].removeprefix("relationship."),
                        status=state,
                        event=v["event"],
                        targets=data["targets"],
                        evidence_events=data["evidence_events"],
                        reason=reason,
                        method=v["method"],
                    )
                )
            related_open = {}
            for link in reviewed:
                for eid in link["evidence_events"]:
                    for issue in db.execute(
                        """SELECT o.event,o.label,o.reason FROM checks e JOIN current_checks o
                             ON o.page_id=e.page_id AND o.row_key=e.row_key
                             WHERE e.event=? AND o.status='open'""",
                        (eid,),
                    ):
                        related_open[issue["event"]] = dict(issue)
            candidates = [
                dict(v)
                for v in db.execute(
                    "SELECT relation,target_key,resolution FROM intake.links WHERE source_record=?",
                    (rid,),
                )
            ]
            previous = [
                dict(v)
                for v in db.execute(
                    """SELECT event,scope,field,status,reading_json,method,reason FROM current_checks
                        WHERE page_id=? AND record_id=? AND scope<>?""",
                    (pid, rid, SCOPE),
                )
            ]
            source_box = json.loads(c["box_json"])
            nearby = [
                dict(v)
                for v in db.execute(
                    """SELECT event,scope,row_key,field,status,reading_json,method,reason
                        FROM current_checks WHERE page_id=? AND record_id IS NULL AND scope<>?
                        AND json_extract(box,'$[0]')<=? AND json_extract(box,'$[1]')<=?
                        AND json_extract(box,'$[2]')>=? AND json_extract(box,'$[3]')>=?
                        ORDER BY event DESC LIMIT 12""",
                    (pid, SCOPE, *source_box),
                )
            ]
            yield dict(
                record_id=rid,
                page_id=pid,
                source_sha256=c["sha256"],
                sheet=c["sheet_number"],
                pdf_page=c["pdf_page"],
                view=c["heading"],
                box=json.loads(c["box_json"]),
                label=c["label"],
                requested_relation=relation,
                relationship_status=(
                    "mapped—relationship unverified"
                    if not reviewed
                    else reviewed[0]["status"]
                    if relation
                    else "see individual relationship checks"
                ),
                relationship_checks=reviewed,
                extracted_links=candidates,
                other_anchored_readings=previous,
                overlapping_review_context=nearby,
                related_open=list(related_open.values()),
            )
