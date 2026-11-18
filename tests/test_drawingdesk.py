import contextlib
import io
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import fitz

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

    def test_full_workflow_and_recall(self):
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
