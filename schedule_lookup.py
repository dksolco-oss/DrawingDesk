"""Answer a single-table comparison from current, source-checked schedule fields."""

from collections import defaultdict
from contextlib import closing
import json

from ledger import OPEN_BY_ITEM, connect, source_current


def summarize(root, scope, by, compare, page_id=None, plan=None):
    fields = list(dict.fromkeys([by, *compare]))
    with closing(connect(root)) as db, db:
        db.execute("BEGIN")
        planned_keys = None
        if plan is not None:
            choices = [
                t
                for t in json.loads(plan.read_text(encoding="utf-8-sig"))["tables"]
                if t["scope"].casefold() == scope.casefold()
                and (not page_id or t["page_id"] == page_id)
            ]
            tables = [
                {
                    "page_id": t["page_id"],
                    "schedule": t["scope"],
                    "source_rows": len(t["rows"]),
                }
                for t in choices
            ]
            if len(choices) == 1:
                t = choices[0]
                planned_keys = {
                    row if isinstance(row, str) else row["key"] for row in t["rows"]
                }
                if source_current(root, db, t["page_id"])["sha"] != t["sha"] or len(
                    planned_keys
                ) != len(t["rows"]):
                    raise ValueError("Stale or duplicate planned row identities.")
        elif db.execute(
            "SELECT 1 FROM sqlite_master WHERE name='reviewed_tables'"
        ).fetchone():
            tables = db.execute(
                "SELECT page_id,schedule,source_rows FROM reviewed_tables "
                "WHERE schedule=? COLLATE NOCASE AND (? IS NULL OR page_id=?)",
                (scope, page_id, page_id),
            ).fetchall()
        else:
            return {
                "status": "coverage unavailable; supply the source-based review plan",
                "scope": scope,
            }
        if len(tables) != 1:
            return {
                "status": "select a reviewed table and issue",
                "pages": [t["page_id"] for t in tables],
            }
        table = tables[0]
        pid, scope, expected = (
            table[k] for k in ("page_id", "schedule", "source_rows")
        )
        page = source_current(root, db, pid)
        source = {
            "issue": page["set_id"],
            "sheet": page["sheet"],
            "pdf_page": page["pdf_page"],
        }
        checks = db.execute(
            "SELECT row_key, label, field, reading_json, status, event FROM current_checks "
            "WHERE page_id=? AND scope=? ORDER BY event",
            (pid, scope),
        )
        rows = defaultdict(dict)
        labels = {}
        events = []
        for key, label, field, reading, status, event in checks:
            labels[key] = label
            if field in fields and status in {"added", "confirmed", "corrected"}:
                rows[key][field] = json.loads(reading)
                events.append(event)
        missing = {
            key: [f for f in fields if f not in rows[key] or rows[key][f] is None]
            for key in labels
        }
        missing = {key: names for key, names in missing.items() if names}
        if (
            expected != len(labels)
            or missing
            or not expected
            or (planned_keys is not None and set(labels) != planned_keys)
        ):
            return {
                "status": "incomplete",
                "source": source,
                "expected_rows": expected,
                "located_rows": len(labels),
                "missing_or_open": missing,
            }
        groups = defaultdict(list)
        for key in labels:
            groups[
                json.dumps(rows[key][by], ensure_ascii=False, sort_keys=True)
            ].append(key)
        comparison = []
        for value, keys in groups.items():
            entry = {by: json.loads(value), "tags": [labels[key] for key in keys]}
            for field in compare:
                vals = {key: rows[key][field] for key in keys}
                first = vals[keys[0]]
                entry[field] = first if all(v == first for v in vals.values()) else vals
            comparison.append(entry)
        related = db.execute(
            f"SELECT DISTINCT o.label,o.reason FROM ({OPEN_BY_ITEM}) o "
            "JOIN current_checks c ON c.page_id=o.owner_page AND c.row_key=o.owner_row "
            "WHERE c.page_id=? AND c.scope=?",
            (pid, scope),
        ).fetchall()
        return {
            "status": "verified",
            "source": source,
            "scope": scope,
            "rows": expected,
            "distinct_values": len(groups),
            "grouped_by": by,
            "groups": comparison,
            "first_evidence_event": min(events),
            "last_evidence_event": max(events),
            "related_open": [dict(r) for r in related],
        }
