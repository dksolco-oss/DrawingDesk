import contextlib
import io
import json
import os
import tempfile
import subprocess
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

from pdf_api import fitz

from drawingdesk import main


class DrawingDeskTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.base = Path(self.tmp.name)
        self.intake = self.base / "intake"
        env = patch.dict(
            os.environ, DRAWINGDESK_CATALOG=str(self.base / "private" / "jobs.json")
        )
        env.start()
        self.addCleanup(env.stop)
        with fitz.open() as doc:
            p = doc.new_page()
            p.insert_text((70, 70), "EQUIPMENT SCHEDULE")
            p.insert_text((70, 100), "UNIT-A   Supply 1250 CFM")
            doc.save(self.base / "demo.pdf")
        self.manifest = self.base / "manifest.json"
        self.manifest.write_text(
            json.dumps(
                {
                    "packages": [
                        {
                            "id": "demo-issue1",
                            "pdf": "demo.pdf",
                            "trade": "mechanical",
                            "issue": "First issue",
                            "sheets": [
                                {"sheet": "M-100", "title": "Equipment schedule"}
                            ],
                        }
                    ]
                }
            )
        )
        self.run_cli(
            "init",
            "--manifest",
            str(self.manifest),
            "--name",
            "Demo North",
            "--job",
            str(self.intake),
        )
        self.pid = "demo-issue1-p001"

    def run_cli(self, *args):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            main(list(args))
        return out.getvalue()

    def run_job(self, *args):
        return self.run_cli(*args, "--job", "Demo North")

    def setup_review(self):
        self.run_job("prepare", "--page", self.pid)
        self.run_job("finish-page", "--page", self.pid)
        self.run_job("handoff", "mechanical")
        self.run_job("coordinate", "--require-complete")
        self.run_job("index")
        self.sha = json.loads((self.intake / "register/sets.jsonl").read_text())[
            "sha256"
        ]
        self.fact = {
            "page_id": self.pid,
            "sha": self.sha,
            "box": [70, 85, 220, 105],
            "scope": "equipment",
            "row_key": "unit-a",
            "label": "UNIT-A",
            "field": "supply_cfm",
            "record_id": None,
            "reading": 1250,
            "status": "added",
            "reason": "Printed in the source row",
            "method": "Rendered schedule check",
            "prior_event": None,
        }
        self.input = self.base / "fact.json"
        self.plan = self.base / "review-plan.json"
        self.plan.write_text(
            json.dumps(
                {
                    "tables": [
                        {
                            "page_id": self.pid,
                            "sha": self.sha,
                            "scope": "equipment",
                            "rows": ["unit-a"],
                            "fields": ["supply_cfm"],
                        }
                    ]
                }
            )
        )

    def test_cli_starts_with_parseable_json_outside_checkout(self):
        engine = Path(__file__).resolve().parents[1] / "drawingdesk.py"
        response = subprocess.check_output(
            [sys.executable, "-B", str(engine), "find", "Demo North"],
            cwd=self.base,
            text=True,
            encoding="utf-8",
        )
        self.assertEqual(json.loads(response)["name"], "Demo North")

    def test_full_workflow_and_recall(self):
        self.assertIn(
            "START HERE.md", (self.intake / "AGENTS.md").read_text(encoding="utf-8")
        )
        if os.name == "nt":
            self.assertIn(
                'browse --job "."',
                (self.intake / "Search drawings.cmd").read_text(encoding="utf-8"),
            )
        self.assertEqual(
            json.loads(self.run_cli("find", "north"))["name"], "Demo North"
        )
        self.setup_review()
        with self.assertRaisesRegex(ValueError, "still need"):
            self.run_job("check", "--plan", str(self.plan))
        self.run_job("crop", "--page", self.pid, "--box", "60", "80", "230", "110")
        self.input.write_text(json.dumps(self.fact))
        event = int(self.run_job("record", str(self.input)))
        result = json.loads(
            self.run_job("lookup", "--row", "unit-a", "--field", "supply_cfm")
        )
        self.assertEqual(
            (
                result["event"],
                result["physical_page"],
                json.loads(result["reading_json"]),
            ),
            (event, 1, 1250),
        )
        self.assertIn(
            "1 planned fields checked", self.run_job("check", "--plan", str(self.plan))
        )
        self.assertEqual(
            len(self.run_job("history", "--row", "unit-a").splitlines()), 1
        )
        self.assertTrue((self.intake / "Verification" / "Page map.html").is_file())
        with self.assertRaisesRegex(ValueError, "Another review exists"):
            self.run_job("record", str(self.input))
        self.fact.update(prior_event=event, status="corrected", reading="1,250 CFM")
        self.input.write_text(json.dumps(self.fact))
        self.run_job("record", str(self.input))
        self.assertEqual(
            len(self.run_job("history", "--row", "unit-a").splitlines()), 2
        )
        self.run_job("index")
        self.assertEqual(
            json.loads(self.run_job("lookup", "--row", "unit-a"))["status"], "corrected"
        )

    def test_linked_open_decision_agrees_across_lookup_item_and_schedule(self):
        self.setup_review()
        self.input.write_text(json.dumps(self.fact))
        self.run_job("record", str(self.input))
        issue = dict(
            self.fact,
            scope="coordination",
            row_key="decision",
            field="governing_size",
            reading=None,
            status="open",
            reason="Two supplied values disagree.",
            applies_to=["unit-a"],
        )
        self.input.write_text(json.dumps(issue))
        event = int(self.run_job("record", str(self.input)))

        def reads():
            return (
                json.loads(
                    self.run_job("lookup", "--row", "unit-a", "--field", "supply_cfm")
                )["related_open"],
                json.loads(self.run_job("item", "unit-a", "--fields", "supply_cfm"))[
                    "open_decisions"
                ],
                json.loads(
                    self.run_job(
                        "schedule",
                        "equipment",
                        "--by",
                        "supply_cfm",
                        "--plan",
                        str(self.plan),
                    )
                )["related_open"],
            )

        # Rechecking an open issue may repeat its links; all three lookup paths
        # must return the current decision only once.
        issue.update(prior_event=event, reason="Clarification still outstanding")
        self.input.write_text(json.dumps(issue))
        event = int(self.run_job("record", str(self.input)))
        for hits in reads():
            self.assertEqual([h["reason"] for h in hits], [issue["reason"]])
        self.input.write_text(
            json.dumps(
                dict(
                    issue,
                    prior_event=event,
                    status="corrected",
                    reading="Clarified",
                    applies_to=[],
                )
            )
        )
        self.run_job("record", str(self.input))
        for hits in reads():
            self.assertEqual(hits, [])

    def test_schedule_compares_only_requested_verified_fields(self):
        self.setup_review()
        args = ("schedule", "equipment", "--by", "supply_cfm", "--plan", str(self.plan))
        self.assertEqual(json.loads(self.run_job(*args))["status"], "incomplete")
        self.input.write_text(json.dumps(self.fact))
        event = int(self.run_job("record", str(self.input)))
        result = json.loads(self.run_job(*args))
        self.assertEqual(
            (result["status"], result["rows"], result["distinct_values"]),
            ("verified", 1, 1),
        )
        self.assertEqual(result["groups"][0]["tags"], ["UNIT-A"])
        self.assertEqual(
            json.loads(self.run_job(*args, "--compare", "unknown"))["status"],
            "incomplete",
        )
        self.fact.update(status="open", reading=None, prior_event=event)
        self.input.write_text(json.dumps(self.fact))
        self.run_job("record", str(self.input))
        self.assertEqual(json.loads(self.run_job(*args))["status"], "incomplete")

    def test_callout_relationship_is_on_demand_scoped_and_reusable(self):
        self.setup_review()
        origin = self.pid + "/r00002"
        lookup = ("lookup", "--record-id", origin, "--relation", "schedule")
        missing = json.loads(self.run_job(*lookup))
        self.assertEqual(
            missing["relationship_status"], "mapped—relationship unverified"
        )
        self.assertEqual(
            json.loads(self.run_job("lookup", "1250 CFM"))["record_id"], origin
        )
        # A region can be an independently identified target.
        target = self.pid + "/page"
        f = dict(
            record_id=origin,
            sha=self.sha,
            box=missing["box"],
            relation="schedule",
            outcome="verified",
            targets=[dict(id=target, sha=self.sha)],
            method="Checked the rendered schedule",
            reason="Callout belongs to the cited schedule region.",
            prior_event=None,
        )

        def save():
            self.input.write_text(json.dumps(f))
            return int(self.run_job("record-link", str(self.input)))

        f["targets"][0]["sha"] = "wrong"
        with self.assertRaisesRegex(ValueError, "fingerprint"):
            save()
        f["targets"][0]["sha"] = self.sha
        first = save()
        answer = json.loads(self.run_job(*lookup))
        self.assertEqual(answer["relationship_status"], "verified")
        self.assertEqual(answer["relationship_checks"][0]["targets"][0]["id"], target)
        self.assertEqual(
            json.loads(
                self.run_job("map", "--record-id", origin, "--relation", "room")
            )["relationship_status"],
            "mapped—relationship unverified",
        )
        with self.assertRaisesRegex(ValueError, "Another review"):
            save()
        f.update(
            outcome="unclear",
            reason="Conflicting view; confirmation needed.",
            targets=[],
            prior_event=first,
        )
        second = save()
        current = json.loads(self.run_job(*lookup))
        self.assertEqual(current["relationship_status"], "checked—unclear")
        self.assertEqual(current["relationship_checks"][0]["event"], second)
        self.assertEqual(len(self.run_job("history", "--row", origin).splitlines()), 2)

    def test_item_returns_capacity_room_and_open_decision_in_one_read(self):
        import item_lookup

        self.setup_review()

        def save(field, value, status="added", prior=None):
            fact = dict(
                self.fact, field=field, reading=value, status=status, prior_event=prior
            )
            self.input.write_text(json.dumps(fact))
            return int(self.run_job("record", str(self.input)))

        capacity = save("cooling_total", "60")
        save("served_area", "Example room")
        save("plan_cooling_tons", 4)
        decision = save("final_cooling_tons", None, "open")
        save(
            "cooling_total_unit_basis",
            {"unit": "MBH", "value_event": capacity, "basis_event": decision},
        )
        sql = []
        original = item_lookup.connect

        def traced(root):
            db = original(root)
            db.set_trace_callback(sql.append)
            return db

        with patch.object(item_lookup, "connect", traced):
            out = json.loads(
                self.run_job(
                    "item",
                    "UNIT-A",
                    "--fields",
                    "served_area",
                    "plan_cooling_tons",
                    "cooling_total",
                )
            )
        self.assertEqual(len(sql), 1)
        self.assertEqual(
            out["calculated_equivalents"][0]["schedule_equivalent_tons"], 5
        )
        self.assertEqual(out["open_decisions"][0]["event"], decision)
        self.assertEqual(
            {r["field"]: r["value"] for r in out["readings"]},
            {
                "cooling_total": "60",
                "served_area": "Example room",
                "plan_cooling_tons": 4,
            },
        )
        save("cooling_total", "72", "corrected", capacity)
        self.assertEqual(
            json.loads(self.run_job("item", "unit-a"))["calculated_equivalents"], []
        )
        self.assertEqual(json.loads(self.run_job("item", "unit"))["pages"], {})

    def test_item_printed_marks_grouped_tags_and_unverified_fallback(self):
        self.setup_review()

        def add(key, label, field, value, scope="fixture connections"):
            self.input.write_text(
                json.dumps(
                    dict(
                        self.fact,
                        row_key=key,
                        label=label,
                        field=field,
                        reading=value,
                        scope=scope,
                    )
                )
            )
            self.run_job("record", str(self.input))

        for row, size in [("row-01", "2 inch"), ("row-02", "3 inch")]:
            add(row, "101A", "size", size, "openings")
        for field, value in [("mark", "EF-5,8,10:14"), ("cfm", 225)]:
            add("fan-group-1", "Fan group", field, value)

        def view(tag, *args):
            return json.loads(self.run_job("item", tag, *args))

        duplicate = view(
            "101A", "--fields", "size", "--scope", "openings", "--issue", "demo-issue1"
        )
        self.assertEqual(
            [(r["row"], r["value"]) for r in duplicate["readings"]],
            [("row-01", "2 inch"), ("row-02", "3 inch")],
        )
        for tag in ("ef-5", "EF-8", "EF-12"):
            self.assertEqual(view(tag, "--fields", "cfm")["readings"][0]["value"], 225)
        self.assertEqual(view("EF-1")["match_status"], "no verified item match")
        self.assertEqual(view("EF-8", "--trade", "architectural")["pages"], {})
        self.assertEqual(
            view("101A", "--fields", "rating")["requested_fields_without_reading"],
            ["rating"],
        )
        mapped = view(self.pid + "/r00002")
        self.assertEqual(mapped["readings"], [])
        self.assertEqual(
            mapped["mapped_candidates_only"][0]["record"], self.pid + "/r00002"
        )

    def test_search_tolerates_names_and_preserves_identity(self):
        from search_window import render_search, render_item

        self.setup_review()
        for tag, area in [("WH-2", "Receiving Office"), ("WH-12", "Shipping Office")]:
            for field, value in [("served_area", area), ("storage_gal", 20)]:
                self.input.write_text(
                    json.dumps(
                        dict(
                            self.fact,
                            row_key=tag.lower(),
                            label=tag,
                            field=field,
                            reading=value,
                            scope="Fixture connection schedule",
                        )
                    )
                )
                self.run_job("record", str(self.input))

        def search(term, *opts):
            return json.loads(self.run_job("search", term, *opts))["suggestions"]

        for term in (
            "watr heeter 2",
            "waterheater 2",
            "WH2",
            "2 water heat",
            "recieving ofice",
        ):
            with self.subTest(term=term):
                best = search(term)[0]
                self.assertEqual(
                    (best["label"], best["page"], best["evidence"]),
                    ("WH-2", self.pid, "has verified fields"),
                )
        self.assertFalse(search("WH 22"))
        self.assertFalse(search("qzxkvt"))
        self.assertFalse(search("recieving ofice", "--trade", "electrical"))
        self.assertTrue(
            any(r["evidence"] == "mapped only" for r in search("EQUIPMNT SCHED"))
        )
        partial = json.loads(self.run_job("item", "watr heeter 2"))
        self.assertEqual(partial["readings"], [])
        self.assertEqual(partial["suggestions"][0]["label"], "WH-2")
        with patch(
            "item_search.search_items",
            side_effect=AssertionError("Exact hit ran fuzzy search"),
        ):
            self.assertEqual(
                json.loads(self.run_job("item", "WH-2", "--fields", "storage_gal"))[
                    "readings"
                ][0]["value"],
                20,
            )
        self.assertIn(
            "WH-2", render_search(self.intake, "Demo", {"q": "recieving ofice"})
        )
        self.assertIn(
            "Receiving Office",
            render_item(
                self.intake,
                {
                    "page": self.pid,
                    "row": "wh-2",
                    "scope": "Fixture connection schedule",
                },
            ),
        )

    def test_full_phrase_combines_equipment_and_area_on_the_same_verified_row(self):
        self.setup_review()
        for tag, room, kind in [
            ("E-3", "Receiving Office 20", "Electric water heater"),
            ("E-8", "Dispatch Office 21", "Electric water heater"),
            ("E-6", "Records Office 19", "Supply fan"),
        ]:
            for field, reading in [("area_served", room), ("description", kind)]:
                self.input.write_text(
                    json.dumps(
                        dict(
                            self.fact,
                            row_key=tag,
                            label=tag,
                            field=field,
                            reading=reading,
                            scope="Equipment",
                        )
                    )
                )
                self.run_job("record", str(self.input))

        def matches(phrase):
            return json.loads(self.run_job("search", phrase))["suggestions"]

        noun_phrase = "hot watter tank by the recieving ofice"
        full_question = f"For Demo North, how many gallons is the {noun_phrase}, and what’s its electrical input?"
        for query in (noun_phrase, full_question):
            hits = matches(query)
            self.assertEqual(hits[0]["label"], "E-3")
            self.assertEqual(hits[0]["evidence"], "has verified fields")
            self.assertNotIn("E-8", [hit["label"] for hit in hits])
        self.assertEqual(
            matches("hot watter tank by the dispatch ofice")[0]["label"], "E-8"
        )
        self.assertFalse(matches(noun_phrase + " 999"))
        self.assertFalse(matches("hot water tank by the records office"))

    def test_first_search_answers_or_asks_on_identity(self):
        from search_window import render_search

        self.setup_review()

        def add(tag, room, field, value, **extra):
            self.input.write_text(
                json.dumps(
                    dict(
                        self.fact,
                        row_key=tag,
                        label=tag,
                        field=field,
                        reading=value,
                        **extra,
                    )
                )
            )
            self.run_job("record", str(self.input))

        for tag, room, gallons, kw in [
            ("WH-3", "Receiving Office", 24, 3),
            ("WH-8", "Dispatch Office", 50, 9),
        ]:
            for field, value in [
                ("area_served", room),
                ("storage_gal", gallons),
                ("input_kw", kw),
            ]:
                add(tag, room, field, value)
        add(
            "WH-3",
            "Receiving Office",
            "selection",
            None,
            scope="coordination",
            status="open",
            reason="Final selection awaiting approval.",
        )

        def search(q, *args):
            return json.loads(self.run_job("search", q, *args))

        query = "hot watter tank by the recieving ofice"
        result = search(query, "--fields", "storage_gal", "input_kw")
        self.assertEqual(result["status"], "verified")
        self.assertEqual(
            {r["field"]: r["value"] for r in result["answer"]["readings"]},
            {"storage_gal": 24, "input_kw": 3},
        )
        self.assertEqual(result["answer"]["open_decisions"][0]["field"], "selection")
        self.assertEqual(result["answer"]["pages"][self.pid]["pdf_page"], 1)
        unclear = search("water heater", "--limit", "1")
        self.assertEqual(unclear["status"], "ambiguous")
        self.assertIsNone(unclear["answer"])
        for room in ("Receiving Office", "Dispatch Office"):
            self.assertIn(room, unclear["question"])
        self.assertEqual(
            search(query, "--fields", "missing")["status"], "needs_verification"
        )
        self.assertEqual(search("qzxkvt")["status"], "no_match")
        self.assertIn("storage_gal", render_search(self.intake, "Demo", {"q": query}))
        self.assertIn(
            "Did you mean", render_search(self.intake, "Demo", {"q": "water heater"})
        )

    def test_source_change_blocks_reuse(self):
        self.setup_review()
        self.input.write_text(json.dumps(self.fact))
        self.run_job("record", str(self.input))
        with (self.intake / "sources" / "demo-issue1.pdf").open("ab") as f:
            f.write(b"changed")
        with self.assertRaisesRegex(ValueError, "differs"):
            self.run_job("lookup", "--row", "unit-a")
        self.assertTrue(self.run_job("history", "--row", "unit-a"))

    def test_conflicting_registration_preserves_original(self):
        with self.assertRaisesRegex(ValueError, "already belongs"):
            self.run_cli(
                "init",
                "--manifest",
                str(self.manifest),
                "--name",
                "Demo North",
                "--job",
                str(self.base / "other"),
            )
        self.assertFalse((self.base / "other").exists())

    def test_polygon_crop_with_whiteout_and_reviewer_page_map_layer(self):
        from PIL import Image

        self.setup_review()
        # Crop with triangular polygon
        poly_coords = ["60", "80", "200", "80", "150", "120"]
        dest_str = self.run_job(
            "crop", "--page", self.pid, "--polygon", *poly_coords, "--scale", "2"
        ).strip()
        crop_path = Path(dest_str)
        self.assertTrue(crop_path.is_file())
        with Image.open(crop_path) as im:
            self.assertEqual(im.format, "PNG")
            # Top-left corner (0,0) is in the margin outside the triangle and must be pure white (#FFFFFF)
            pixel = im.getpixel((0, 0))[:3]
            self.assertEqual(pixel, (255, 255, 255))

        # Record fact with polygon coordinates and open review status
        poly_fact = dict(
            self.fact,
            box=[60, 80, 200, 80, 150, 120],
            field="notes",
            reading="raster schedule note",
            status="open",
            reason="unclear raster text in polygon",
            image="evidence/" + crop_path.name,
        )
        self.input.write_text(json.dumps(poly_fact))
        event = int(self.run_job("record", str(self.input)))
        self.assertGreater(event, 0)

        # Refresh index and verify Page map.html includes the Reviewer Layer and polygon
        self.run_job("index")
        page_map_content = (
            self.intake / "Verification" / "Page map.html"
        ).read_text(encoding="utf-8")
        self.assertIn("Reviewer Layer", page_map_content)
        self.assertIn("red polygon", page_map_content)
        self.assertIn("<polygon points=", page_map_content)
        self.assertIn(crop_path.name, page_map_content)
