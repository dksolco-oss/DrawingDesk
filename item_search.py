"""Rank source-located drawing items for a phrase without treating a suggestion as verification."""

from contextlib import closing
from difflib import SequenceMatcher
from functools import lru_cache
import heapq
import json
import re
import sqlite3
import unicodedata

from common import within
from ledger import connect, source_current

# Vocabulary for discovery only. Exact lookup remains responsible for any answer.
FAMILIES = {
    "rtu": ("rooftop unit", "roof top unit"),
    "wh": ("water heater", "hot water heater"),
    "ef": ("exhaust fan", "extract fan"),
    "ahu": ("air handling unit", "air handler"),
    "vav": ("variable air volume",),
    "bp": ("base plate",),
    "wf": ("wall footing",),
    "wc": ("water closet",),
    "lav": ("lavatory",),
    "rcp": ("reflected ceiling plan",),
    "fd": ("floor drain",),
    "vct": ("vinyl composition tile",),
    "rtus": ("rtu", "rooftop units"),
    "restroom": ("bathroom", "restrooms", "bathrooms"),
    "fixture": ("fixtures",),
    "footing": ("footings",),
    "light": ("lighting", "lights"),
}
OMIT = {
    "a",
    "an",
    "the",
    "at",
    "of",
    "for",
    "in",
    "with",
    "on",
    "to",
    "my",
    "show",
    "me",
    "find",
    "please",
    "by",
    "near",
    "next",
    "around",
    "that",
    "number",
}
DESCRIPTORS = {
    "served_area",
    "room_name",
    "equipment_location",
    "room_as_printed",
    "description",
    "item",
    "model",
    "basis_of_design",
    "mark",
    "item_mark",
    "door_mark",
    "column_location",
    "window_mark",
    "sheet_mark",
    "panel_mark",
    "product_number",
    "hardware",
    "type",
    "location_service",
    "manufacturer",
}


@lru_cache(maxsize=60000)
def tokens(value):
    clean = (
        unicodedata.normalize("NFKC", value)
        .casefold()
        .replace("’", "")
        .replace("'", "")
    )
    return tuple(re.findall(r"[^\W\d_]+|\d+(?:\.\d+)?", clean))


def expanded(parts):
    out = set(parts)
    for term, phrases in FAMILIES.items():
        for phrase in phrases:
            words = tokens(phrase)
            if (
                term in parts
                or "".join(words) in parts
                or (
                    len(words) <= len(parts)
                    and any(
                        parts[i : i + len(words)] == words
                        for i in range(len(parts) - len(words) + 1)
                    )
                )
            ):
                out.add(term)
                out.update(words)
                out.add("".join(words))
    return out


def similarity(q, word):
    if q == word:
        return 1.0
    if q[0].isdigit() or word[0].isdigit():
        return 0.0
    if len(q) >= 2 and word.startswith(q):
        return 0.88 if len(q) > 2 else 0.75
    if len(q) < 3 or abs(len(q) - len(word)) > max(2, len(q) // 3):
        return 0.0
    # Very short tags may have a transposed pair; never change their numeric suffix.
    ratio = SequenceMatcher(None, q, word, autojunk=False).ratio()
    if len(q) == len(word) == 3 and sorted(q) == sorted(word) and ratio >= 2 / 3:
        return 0.78
    return ratio if ratio >= 0.73 else 0.0


class Ranker:
    def __init__(self, query):
        self.raw = tokens(query)
        self.q = tuple(
            dict.fromkeys(
                w
                for w in self.raw
                if w not in OMIT
                or len(self.raw) == 1
                or (w == "a" and any(t[0].isdigit() for t in self.raw))
            )
        )
        self.score_word = lru_cache(maxsize=60000)(similarity)
        self.vector = lru_cache(maxsize=32000)(self._vector)

    def _vector(self, value):
        words = expanded(tokens(value))
        return tuple(
            max((self.score_word(q, w) for w in words), default=0.0) for q in self.q
        )

    def score(self, label, context, descriptions):
        primary = self.vector(label)
        ctx = self.vector(context)
        best = 0.0
        matched = label
        for desc in ("", *descriptions):
            vec = self.vector(desc)
            vals = [max(a, 0.97 * b, 0.83 * c) for a, b, c in zip(primary, vec, ctx)]
            if any(
                q[0].isdigit() and max(a, b) == 0
                for q, a, b in zip(self.q, primary, vec)
            ):
                continue
            if (
                not vals
                or min(vals) < 0.60
                or not any(max(a, b) > 0 for a, b in zip(primary, vec))
            ):
                continue
            score = sum(vals) / len(vals)
            if self.raw == tokens(label):
                score += 0.17
            elif desc and self.raw == tokens(desc):
                score += 0.14
            if (
                not (self.raw == tokens(label) or desc and self.raw == tokens(desc))
                and len(tokens(desc if desc else label)) > 24
            ):
                score -= 0.045
            if score > best:
                best = score
                matched = (
                    desc
                    if desc
                    and any(
                        b > a and b > c * 0.83 for a, b, c in zip(primary, vec, ctx)
                    )
                    else label
                )
        return best, matched


def verified_items(db, params):
    sql = """SELECT c.page_id,c.scope,c.row_key,c.label,c.field,c.reading_json,c.status,c.record_id,
                  c.set_id,c.sheet,c.pdf_page,c.trade,c.box
           FROM current_checks c WHERE c.scope<>'Callout relationships'
           AND (:page IS NULL OR c.page_id=:page) AND (:trade IS NULL OR c.trade=:trade COLLATE NOCASE)
           AND (:issue IS NULL OR c.set_id=:issue COLLATE NOCASE) AND (:scope IS NULL OR c.scope=:scope COLLATE NOCASE)
           ORDER BY c.page_id,c.scope,c.row_key,c.event"""
    groups = {}
    for r in db.execute(sql, params):
        key = r["page_id"], r["scope"], r["row_key"]
        if key not in groups:
            groups[key] = (
                dict(
                    page=r["page_id"],
                    issue=r["set_id"],
                    sheet=r["sheet"],
                    pdf_page=r["pdf_page"],
                    trade=r["trade"],
                    scope=r["scope"],
                    row=r["row_key"],
                    label=r["label"],
                    box=json.loads(r["box"]),
                    record=r["record_id"],
                    evidence="open review",
                ),
                [],
            )
        result, descs = groups[key]
        if r["status"] == "open":
            continue
        result["evidence"] = "has verified fields"
        if r["field"] in DESCRIPTORS:
            val = json.loads(r["reading_json"])
            if isinstance(val, str) and val != result["label"] and val not in descs:
                descs.append(val)
    return groups.values()


def mapped_items(db, params):
    sql = """SELECT c.page_id,c.set_id,c.sheet_number,c.pdf_page,s.assigned_trade,c.heading,c.record_id,c.label,c.source_text,c.kind,c.box_json,c.sha256
        FROM citations c JOIN sheets s USING(page_id)
        WHERE (:page IS NULL OR c.page_id=:page) AND (:trade IS NULL OR s.assigned_trade=:trade COLLATE NOCASE)
        AND (:issue IS NULL OR c.set_id=:issue COLLATE NOCASE) AND (:scope IS NULL OR c.heading=:scope COLLATE NOCASE)"""
    return db.execute(sql, params)


def search_items(
    root, query, *, page=None, trade=None, issue=None, scope=None, limit=8
):
    if not query.strip() or not 1 <= limit <= 50:
        raise ValueError("Supply a search phrase and a limit between 1 and 50.")
    rank = Ranker(query)
    if not rank.q:
        return []
    params = dict(page=page, trade=trade, issue=issue, scope=scope)
    top = []
    sequence = 0

    def offer(score, matched, item):
        nonlocal sequence
        sequence += 1
        # Length is only a tie-breaker; short printed labels read better than paragraphs.
        ent = (round(score, 6), -len(matched), -sequence, matched, item)
        if len(top) < limit:
            heapq.heappush(top, ent)
        elif ent[:3] > top[0][:3]:
            heapq.heapreplace(top, ent)

    with closing(connect(root)) as db:
        reviewed = set()
        for obj, descs in verified_items(db, params):
            if obj["record"]:
                reviewed.add(obj["record"])
            score, matched = rank.score(
                obj["label"],
                obj["scope"] + " " + obj["trade"] + " " + obj["sheet"],
                descs,
            )
            if score:
                offer(score + 0.07, matched, obj)
        path = within(root, root / "project.sqlite")
        if path.is_file():
            with closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True)) as raw:
                for (
                    pid,
                    sid,
                    sheet,
                    num,
                    tr,
                    heading,
                    rec,
                    label,
                    body,
                    kind,
                    box,
                    sha,
                ) in mapped_items(raw, params):
                    if rec in reviewed or kind == "sheet_metadata":
                        continue
                    descs = [body] if body and body != label else []
                    score, matched = rank.score(
                        label, heading + " " + tr + " " + sheet, descs
                    )
                    if not score:
                        continue
                    offer(
                        score,
                        matched,
                        dict(
                            page=pid,
                            issue=sid,
                            sheet=sheet,
                            pdf_page=num,
                            trade=tr,
                            scope=heading,
                            record=rec,
                            label=label,
                            box=json.loads(box),
                            evidence="mapped only",
                            kind=kind,
                            intake_sha=sha,
                        ),
                    )
        result = []
        checked = {}
        for _, __, ___, matched, obj in sorted(top, reverse=True):
            if obj["page"] not in checked:
                checked[obj["page"]] = source_current(root, db, obj["page"])["sha"]
            if "intake_sha" in obj and obj.pop("intake_sha") != checked[obj["page"]]:
                raise ValueError("Mapped source fingerprint changed.")
            obj["matched_text"] = matched[:220]
            result.append(obj)
    return result
