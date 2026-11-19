"""Return a tagged item's current, cited readings and open decisions in one ledger SELECT."""

import json
import sqlite3
import re
from contextlib import closing
from decimal import Decimal, InvalidOperation

from common import within
from ledger import OPEN_BY_ITEM, connect, source_current, validate_registered_source


def printed_mark_matches(value, query):
    """Match literal lists and unambiguous numeric continuations such as EF-3,4."""
    if not isinstance(value, str):
        return False
    prefix = ""
    for entry in value.upper().split(","):
        token = entry.strip()
        if token == query:
            return True
        number = re.fullmatch(r"([A-Z][A-Z0-9]*-)([0-9]+)", token)
        if number:
            prefix = number[1]
        elif prefix and token.isdecimal():
            if prefix + token == query:
                return True
        elif prefix and re.fullmatch(r"[0-9]+:[0-9]+", token):
            low, high = map(int, token.split(":"))
            tail = query.removeprefix(prefix)
            if (
                query.startswith(prefix)
                and tail.isdecimal()
                and low <= int(tail) <= high
            ):
                return True
        else:
            prefix = ""
    return False


def mapped_locations(root, tag, page, trade, issue):
    """Locate relevant baseline records on a verification miss; these are search leads."""
    path = within(root, root / "project.sqlite")
    if not path.is_file():
        return []
    sql = """
        SELECT c.record_id,c.kind,c.page_id,c.set_id,c.sheet_number,c.pdf_page,c.label,c.heading,c.box_json,c.sha256
        FROM citations c JOIN sheets s USING(page_id)
        WHERE (c.record_id=:tag COLLATE NOCASE OR c.label=:tag COLLATE NOCASE OR c.source_text=:tag COLLATE NOCASE)
          AND (:page IS NULL OR c.page_id=:page)
          AND (:trade IS NULL OR s.assigned_trade=:trade COLLATE NOCASE)
          AND (:issue IS NULL OR c.set_id=:issue COLLATE NOCASE)
        ORDER BY c.page_id,c.record_id LIMIT 12
    """
    hits = []
    with (
        closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True)) as db,
        closing(connect(root)) as verified,
    ):
        db.row_factory = sqlite3.Row
        checked = {}
        for row in db.execute(sql, dict(tag=tag, page=page, trade=trade, issue=issue)):
            pid = row["page_id"]
            if pid not in checked:
                checked[pid] = source_current(root, verified, pid)["sha"]
            if checked[pid] != row["sha256"]:
                raise ValueError("Intake source and verified page disagree: " + pid)
            hits.append(
                {
                    "record": row["record_id"],
                    "kind": row["kind"],
                    "issue": row["set_id"],
                    "sheet": row["sheet_number"],
                    "pdf_page": row["pdf_page"],
                    "view": row["heading"],
                    "label": row["label"],
                    "box": json.loads(row["box_json"]),
                }
            )
    return hits


def item_lookup(
    root,
    tag,
    fields=(),
    *,
    page=None,
    trade=None,
    issue=None,
    scope=None,
    include_item_decisions=False,
):
    tag = tag.strip()
    if not tag:
        raise ValueError("Supply a printed mark, item name, or record key.")
    # Match an identity once, retrieve the entire physical row, and retain its
    # page and scope. Separate rows may legitimately bear the same printed mark.
    sql = f"""
        WITH identity AS (
            SELECT DISTINCT c.page_id, c.scope, c.row_key
              FROM current_checks c
             WHERE c.scope <> 'Callout relationships'
               AND (:page IS NULL OR c.page_id=:page)
               AND (:trade IS NULL OR c.trade=:trade COLLATE NOCASE)
               AND (:issue IS NULL OR c.set_id=:issue COLLATE NOCASE)
               AND (:scope IS NULL OR c.scope=:scope COLLATE NOCASE)
               AND (c.row_key=:tag COLLATE NOCASE OR c.label=:tag COLLATE NOCASE
                    OR c.record_id=:tag COLLATE NOCASE OR
                    (c.field IN ('mark','item_mark','door_mark','column_location','window_mark','sheet_mark','panel_mark')
                     AND c.status IN ('confirmed','corrected','added') AND json_type(c.reading_json)='text'
                     AND printed_mark_matches(json_extract(c.reading_json,'$'), :tag)))
        ), hit AS (
            SELECT c.* FROM current_checks c JOIN identity USING(page_id,scope,row_key)
        ), item_events AS (
            SELECT * FROM hit
            UNION
            SELECT o.* FROM current_checks o
            WHERE :item_decisions AND o.status='open' AND EXISTS (
                SELECT 1 FROM hit h WHERE h.trade=o.trade AND h.row_key=o.row_key COLLATE NOCASE
                AND h.label=o.label COLLATE NOCASE
            )
            UNION
            SELECT o.* FROM current_checks o WHERE o.event IN (
                SELECT link.event FROM ({OPEN_BY_ITEM}) link
                JOIN hit h ON h.page_id=link.owner_page AND h.row_key=link.owner_row
            )
        )
        SELECT c.*,s.file_path,s.bytes,s.mtime_ns
          FROM item_events c JOIN sources s USING(sha)
         ORDER BY c.event
    """
    with closing(connect(root)) as db:
        db.create_function(
            "printed_mark_matches", 2, printed_mark_matches, deterministic=True
        )
        rows = list(
            db.execute(
                sql,
                dict(
                    tag=tag.upper(),
                    page=page,
                    issue=issue,
                    trade=trade,
                    scope=scope,
                    item_decisions=int(include_item_decisions),
                ),
            )
        )
    pages = {}
    for row in rows:
        pid = row["page_id"]
        if pid not in pages:
            validate_registered_source(root, row, pid)
            pages[pid] = {
                "issue": row["set_id"],
                "sheet": row["sheet"],
                "pdf_page": row["pdf_page"],
            }
    facts, decisions, equivalents = [], [], []
    by_event = {r["event"]: r for r in rows}
    for r in rows:
        value = json.loads(r["reading_json"])
        ref = {
            "field": r["field"],
            "page": r["page_id"],
            "scope": r["scope"],
            "row": r["row_key"],
            "label": r["label"],
            "event": r["event"],
        }
        if r["status"] == "open":
            decisions.append({**ref, "status": "open", "reason": r["reason"]})
        elif r["field"] == "cooling_total_unit_basis" and isinstance(value, dict):
            # Only convert a cooling rate with explicit, still-current unit evidence.
            capacity = by_event.get(value.get("value_event"))
            basis = by_event.get(value.get("basis_event"))
            if (
                not capacity
                or not basis
                or capacity["status"] == "open"
                or capacity["field"] != "cooling_total"
            ):
                continue
            if (capacity["page_id"], capacity["row_key"]) != (
                r["page_id"],
                r["row_key"],
            ) or value.get("unit") != "MBH":
                continue
            if fields and not {
                "cooling_total",
                "schedule_equivalent_tons",
            }.intersection(fields):
                continue
            try:
                mbh = Decimal(str(json.loads(capacity["reading_json"])))
                if not mbh.is_finite():
                    continue
            except InvalidOperation:
                continue
            equivalents.append(
                {
                    "page": capacity["page_id"],
                    "input_MBH": str(mbh),
                    "schedule_equivalent_tons": float(mbh / 12),
                    "basis": "Total cooling capacity divided by 12 MBH per refrigeration ton.",
                    "events": [capacity["event"], r["event"], basis["event"]],
                }
            )
        elif not fields or r["field"] in fields:
            facts.append({**ref, "value": value, "status": r["status"]})
    returned = {f["field"] for f in facts + decisions}
    if equivalents:
        returned.add("schedule_equivalent_tons")
    missing = sorted(set(fields) - returned)
    result = {
        "item": tag,
        "match_status": "matched" if rows else "no verified item match",
        "requested_fields_without_reading": missing,
        "pages": pages,
        "readings": facts,
        "calculated_equivalents": equivalents,
        "open_decisions": decisions,
    }
    if not rows or missing:
        result["mapped_candidates_only"] = mapped_locations(
            root, tag, page, trade, issue
        )
        result["next_step"] = (
            "Check the required field or relationship at the mapped source and save it. An empty result does not establish absence on the drawings."
        )
    if not rows:
        from item_search import search_items

        result["suggestions"] = search_items(
            root, tag, page=page, trade=trade, issue=issue, scope=scope, limit=6
        )
        if result["suggestions"]:
            result["next_step"] = (
                "Use the matching printed label, location or stable row key to resolve the intended item. "
                "When several candidates fit, ask which one. Retrieve the selected evidence before answering."
            )
    return result
