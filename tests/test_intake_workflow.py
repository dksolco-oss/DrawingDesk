import contextlib
import io
import json
import sqlite3
import tempfile
import unittest
from pathlib import Path

from drawingdesk import main
from common import file_hash, save, write_lines


class IntakeWorkflowTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        reg = self.root / "register"
        reg.mkdir()
        self.worker = self.root / "packets" / "electrical"
        self.worker.mkdir(parents=True)
        write_lines(
            reg / "sets.jsonl",
            [
                {
                    "set_id": "el",
                    "trade": "electrical",
                    "package": "A",
                    "filename": "s.pdf",
                    "local_pdf": "s.pdf",
                    "sha256": "hash",
                    "pages": 2,
                }
            ],
        )
        self.pages = [
            {
                "page_id": f"p{i}",
                "set_id": "el",
                "page": i,
                "sheet": f"E00{i}",
                "title": f"Sheet {i}",
                "width_pt": 300,
                "height_pt": 200,
                "rotation": 0,
                "identity_basis": "title",
                "assigned_trade": "electrical",
            }
            for i in (1, 2)
        ]
        write_lines(reg / "sheets.jsonl", self.pages)
        write_lines(
            self.worker / "assignment.jsonl",
            [dict(p, source_sha256="hash") for p in self.pages],
        )
        for name in ("revision_candidates", "issues"):
            write_lines(reg / (name + ".jsonl"), [])
        self.folder = self.worker / "pages" / "p1"
        self.folder.mkdir(parents=True)
        write_lines(
            self.folder / "regions.jsonl",
            [
                {
                    "region_id": "p1/view",
                    "page_id": "p1",
                    "heading": "View",
                    "box": [0, 0, 10, 10],
                }
            ],
        )
        self.row = {
            "record_id": "p1/n",
            "region_id": "p1/view",
            "kind": "note",
            "label": "Note",
            "text": "See M1.",
            "box": [1, 1, 9, 9],
            "fields": {},
            "targets": [{"relation": "cites", "target": "M1"}],
            "status": "extracted_unverified",
        }
        write_lines(self.folder / "records.jsonl", [self.row])
        self.receipt = {
            "page_id": "p1",
            "source_sha256": "hash",
            "region_count": 1,
            "record_count": 1,
            "disposition": "extracted_unverified",
            "gaps": [],
        }
        save(self.folder / "ready.json", self.receipt)

    def cli(self, *args):
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            main([*args, "--job", str(self.root)])
        return buf.getvalue()

    def state(self):
        return json.loads(self.cli("resume", "electrical", "--json"))

    def test_full_set_requires_all_pages_and_seals_and_accepts_documented_partials(
        self,
    ):
        self.cli("handoff", "electrical")
        with self.assertRaisesRegex(ValueError, "Full-set verification incomplete"):
            self.cli("coordinate", "--require-complete")
        p2 = self.folder.with_name("p2")
        p2.mkdir()
        write_lines(p2 / "regions.jsonl", [])
        write_lines(p2 / "records.jsonl", [])
        save(
            p2 / "ready.json",
            dict(
                self.receipt,
                page_id="p2",
                region_count=0,
                record_count=0,
                disposition="partial",
                gaps=["Source field blank."],
            ),
        )
        with self.assertRaisesRegex(ValueError, "Full-set verification incomplete"):
            self.cli("coordinate", "--require-complete")
        self.cli("handoff", "electrical")
        self.cli("coordinate", "--require-complete")
        self.assertIn(
            "Full-set verification passed",
            (self.root / "COORDINATOR STATUS.md").read_text(encoding="utf-8"),
        )

    def test_resume_and_interrupted_tail_are_read_only(self):
        s = self.state()
        self.assertEqual(s["counts"], {"ready": 1, "pending": 1})
        self.assertEqual(s["next"]["sheet"], "E002")
        p2 = self.folder.with_name("p2")
        p2.mkdir()
        path = p2 / "records.jsonl"
        path.write_text('{"record_id":"p2/one"}\n{', encoding="utf-8")
        digest = file_hash(path)
        next_page = self.state()["next"]
        self.assertEqual(next_page["state"], "interrupted")
        ck = next_page["checkpoint"]["records"]
        self.assertEqual(ck["last_id"], "p2/one")
        self.assertIn("line 2", ck["error"])
        self.assertEqual(digest, file_hash(path))
        self.assertFalse((self.root / "project.sqlite").exists())

    def test_reconciliation_and_stale_handoff(self):
        note = self.worker / "HANDOFF.md"
        note.write_text("My trade observations", encoding="utf-8")
        self.cli("handoff", "electrical")
        self.assertEqual(self.state()["handoff"], "current")
        self.assertEqual(note.read_text(), "My trade observations")
        self.cli("coordinate")
        with contextlib.closing(sqlite3.connect(self.root / "project.sqlite")) as db:
            self.assertEqual(
                db.execute("select count(*) from records").fetchone()[0], 1
            )
        report = (self.root / "COORDINATOR STATUS.md").read_text(encoding="utf-8")
        self.assertIn("p1/n · cites · M1", report)
        self.assertIn("p2 · E002 · pending", report)
        write_lines(
            self.folder / "records.jsonl", [dict(self.row, text="Updated finding")]
        )
        self.assertEqual(self.state()["handoff"], "stale")
        self.cli("handoff", "electrical")
        note.write_text("Changed after handoff", encoding="utf-8")
        self.assertEqual(self.state()["handoff"], "stale")

    def test_invalid_packet_preserves_catalog_and_partial_requires_reason(self):
        self.cli("coordinate")
        db = self.root / "project.sqlite"
        digest = file_hash(db)
        save(self.folder / "ready.json", dict(self.receipt, record_count=2))
        self.assertEqual(self.state()["next"]["state"], "invalid")
        with self.assertRaisesRegex(ValueError, "incomplete"):
            self.cli("coordinate")
        self.assertEqual(file_hash(db), digest)
        save(
            self.folder / "ready.json",
            dict(self.receipt, disposition="partial", gaps=[]),
        )
        self.assertEqual(self.state()["next"]["state"], "invalid")
        save(
            self.folder / "ready.json",
            dict(self.receipt, disposition="partial", gaps=["Missing continuation"]),
        )
        self.assertEqual(self.state()["next"]["id"], "p2")
        self.cli("coordinate")
        self.assertIn(
            "Missing continuation",
            (self.root / "COORDINATOR STATUS.md").read_text(encoding="utf-8"),
        )

    def test_stale_assignment_and_wrong_trade(self):
        with self.assertRaisesRegex(ValueError, "Unknown trade"):
            self.cli("resume", "structural")
        write_lines(
            self.worker / "assignment.jsonl",
            [dict(p, source_sha256="different") for p in self.pages],
        )
        with self.assertRaisesRegex(ValueError, "Stale"):
            self.state()
        with self.assertRaisesRegex(ValueError, "incomplete"):
            self.cli("coordinate")
