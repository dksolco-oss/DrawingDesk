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
    "wh": ("water heater", "hot water heater", "hot water tank"),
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
    "area_served",
    "service_area",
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
        variants = [tokens(phrase) for phrase in phrases]
        if term in parts or any(
            "".join(words) in parts
            or any(
                parts[i : i + len(words)] == words
                for i in range(len(parts) - len(words) + 1)
            )
            for words in variants
        ):
            out.add(term)
            for words in variants:
                out.update(words)
                out.add("".join(words))
    return out


def identity_phrase(query):
    """For a quantity question, search the described object; its requested units are not its name."""
    question = query.replace("’", "'").strip()
    match = re.fullmatch(
        r"(?:for [^,?]+,\s*)?how (?:many|much) [a-z][a-z -]{0,34}? (?:is|are|does|do) (.+)",
        question,
        re.I,
    )
    if not match:
        return query
    return re.split(
        r"(?:,\s*|\s+)and\s+(?:what\b|how\b)", match[1], maxsplit=1, flags=re.I
    )[0]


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
        self.raw = tokens(identity_phrase(query))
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
        if not self.q:
            return 0.0, label
        strength = [0.0] * len(self.q)
        matched = label
        best_gain = 0.0
        exact_description = False
        for desc in descriptions:
            vec = self.vector(desc)
            gain = sum(
                max(0.0, d - max(p, 0.83 * c)) for d, p, c in zip(vec, primary, ctx)
            )
            if gain > best_gain:
                best_gain, matched = gain, desc
            strength = [max(old, new) for old, new in zip(strength, vec)]
            exact_description |= self.raw == tokens(desc)
        direct = [max(p, d) for p, d in zip(primary, strength)]
        if not any(direct) or any(
            q[0].isdigit() and d == 0 for q, d in zip(self.q, direct)
        ):
            return 0.0, label
        scores = [max(p, 0.97 * d, 0.83 * c) for p, d, c in zip(primary, strength, ctx)]
        if min(scores) < 0.60:
            return 0.0, label
        score = sum(scores) / len(scores)
        if self.raw == tokens(label):
            score += 0.17
        elif (
            len(mark := tokens(label)) >= 2
            and len(mark) <= 5
            and any(t[0].isdigit() for t in mark)
            and any(
                self.raw[i : i + len(mark)] == mark
                for i in range(len(self.raw) - len(mark) + 1)
            )
        ):
            score += 0.12
        elif exact_description:
            score += 0.14
        elif len(tokens(matched)) > 24:
            score -= 0.045
        return score, matched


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
        if r["field"] in {
            "area_served",
            "served_area",
            "service_area",
            "equipment_location",
            "room_name",
        }:
            area = json.loads(r["reading_json"])
            if isinstance(area, str) and area.strip():
                result["location"] = area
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
    root,
    query,
    *,
    page=None,
    trade=None,
    issue=None,
    scope=None,
    limit=8,
    _identities=None,
):
    if not query.strip() or not 1 <= limit <= 50:
        raise ValueError("Supply a search phrase and a limit between 1 and 50.")
    rank = Ranker(query)
    if not rank.q:
        return []
    params = dict(page=page, trade=trade, issue=issue, scope=scope)
    top = []
    sequence = 0

    def offer(score, matched, item, *, verified_row=False):
        nonlocal sequence
        sequence += 1
        if _identities is not None:
            # Assess distinct candidates before truncating display results. Repeated mapped
            # occurrences of a label cannot crowd an ambiguous verified row off the list.
            if verified_row:
                identity = (
                    "ledger",
                    item["page"],
                    item["row"],
                    item.get("record") or item["scope"],
                )
            else:
                identity = (
                    "map",
                    item["trade"],
                    item["issue"],
                    item["record"]
                    if item.get("kind") in TABLE_ROWS
                    else item["label"].casefold(),
                )
            prior = _identities.get(identity)
            if prior is None or score > prior[0]:
                _identities[identity] = (score, item)
        if verified_row:
            score += 0.07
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
                offer(score, matched, obj, verified_row=True)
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


# Compare lexical scores before the display-only preference for verified results.
# These conservative boundaries are ranking rules, not probabilities.
TABLE_ROWS = {"schedule_row", "column_schedule", "hardware_item"}
CONTEXT_ONLY = {
    "gap",
    "heading",
    "view_title",
    "sheet_metadata",
    "schedule",
    "plan_view",
    "named_view",
}
MIN_ANSWER_SCORE = 0.84
AMBIGUITY_MARGIN = 0.08


def _choice(candidate):
    return {
        k: candidate[k]
        for k in (
            "label",
            "location",
            "trade",
            "issue",
            "sheet",
            "pdf_page",
            "page",
            "scope",
            "row",
            "record",
        )
        if k in candidate
    }


def _choice_text(c):
    context = c.get("location") or c["scope"]
    return f"{c['label']} ({context}, {c['sheet']} p. {c['pdf_page']}, {c['issue']})"


def search_response(
    root, query, *, page=None, trade=None, issue=None, scope=None, limit=8, fields=()
):
    """Return one cited verified result, a clarifying question, or mapped leads."""
    from item_lookup import item_lookup

    identities = {}
    hits = search_items(
        root,
        query,
        page=page,
        trade=trade,
        issue=issue,
        scope=scope,
        limit=limit,
        _identities=identities,
    )
    result = {"query": query, "status": None, "answer": None, "suggestions": hits}
    if not hits:
        return {
            **result,
            "status": "no_match",
            "question": "Can you give another name, room or sheet for the item?",
        }
    ranked = sorted(identities.values(), key=lambda pair: -pair[0])
    top_score = ranked[0][0]
    close = [(score, c) for score, c in ranked if score >= top_score - AMBIGUITY_MARGIN]
    reviewed = [(score, c) for score, c in close if "row" in c]
    # Mapped sightings of the same printed tag in the same discipline and issue are
    # navigation leads. They are never used as proof of a value or of a room link.
    reviewed_marks = {
        (c["issue"], c["trade"], c["label"].casefold()) for _, c in reviewed
    }
    choices = [
        c
        for _, c in close
        if "row" in c
        or not reviewed
        or (
            c.get("kind") not in CONTEXT_ONLY
            and (
                (c["issue"], c["trade"], c["label"].casefold()) not in reviewed_marks
                or c.get("kind") in TABLE_ROWS
            )
        )
    ]
    choices.sort(key=lambda c: c["evidence"] != "has verified fields")
    if len(choices) > 1:
        options = [_choice(c) for c in choices[:3]]
        descriptions = [_choice_text(c) for c in options]
        if len(set(descriptions)) != len(descriptions):
            descriptions = [
                f"{desc} [{c.get('row') or c.get('record')}]"
                for desc, c in zip(descriptions, options)
            ]
        question = "Did you mean " + " or ".join(descriptions) + "?"
        return {
            **result,
            "status": "ambiguous",
            "question": question,
            "choices": options,
            "other_close_candidates": len(choices) - len(options),
        }
    if not reviewed:
        return {
            **result,
            "status": "mapped_only",
            "selected": _choice(choices[0]),
            "next_step": "Verify the requested field at its mapped source before answering.",
        }
    score, candidate = reviewed[0]
    if score < MIN_ANSWER_SCORE:
        return {
            **result,
            "status": "confirm_match",
            "question": "Did you mean " + _choice_text(candidate) + "?",
            "choices": [_choice(candidate)],
        }
    selected = _choice(candidate)
    answer = item_lookup(
        root,
        candidate.get("record") or candidate["row"],
        fields,
        page=candidate["page"],
        scope=scope if candidate.get("record") else candidate["scope"],
        include_item_decisions=True,
    )
    # Only this physical row was selected. If it changed between reads, withhold the answer.
    if any(
        r["row"] != candidate["row"] or r["label"] != candidate["label"]
        for r in answer["readings"]
    ) or not (
        answer["readings"]
        or answer["open_decisions"]
        or answer["calculated_equivalents"]
    ):
        return {
            **result,
            "status": "needs_verification",
            "selected": selected,
            "next_step": "Check the selected row and requested fields.",
        }
    status = (
        "needs_verification"
        if answer["requested_fields_without_reading"]
        else "verified"
        if answer["readings"] or answer["calculated_equivalents"]
        else "open"
    )
    return {**result, "status": status, "selected": selected, "answer": answer}
