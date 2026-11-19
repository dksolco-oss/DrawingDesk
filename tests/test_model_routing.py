"""Exercise the public routing command with no provider session or job required."""

import contextlib
import io
import json
import unittest
from unittest.mock import patch

from drawingdesk import main


class ModelRoutingTests(unittest.TestCase):
    def route(self, state, *flags):
        buf = io.StringIO()
        argv = ["route", state, *flags]
        with (
            contextlib.redirect_stdout(buf),
            patch("subprocess.Popen", side_effect=AssertionError("provider launch")),
            patch("socket.socket.connect", side_effect=AssertionError("network call")),
        ):
            main(argv)
        result = json.loads(buf.getvalue())
        self.assertEqual(result["lead"], "Codex")
        self.assertEqual(result["external_session"], "none")
        self.assertEqual(result["effort"], "high")
        return result

    def test_setup_or_flow_gate_cannot_approve_a_provider_launch(self):
        with (
            contextlib.redirect_stderr(io.StringIO()),
            self.assertRaises(SystemExit) as caught,
        ):
            main(
                [
                    "route",
                    "competing-readings",
                    "--material",
                    "--independent-useful",
                    "--approve",
                    "review",
                ]
            )
        self.assertEqual(caught.exception.code, 2)

    def test_verified_lookup_uses_sol_and_stops(self):
        result = self.route("verified")
        self.assertEqual(
            (result["action"], result["model"], result["effort"]),
            ("answer_and_stop", "GPT-6.2 Sol", "high"),
        )

    def test_local_source_and_item_routes(self):
        for state, action, model in [
            ("item-ambiguous", "ask_which_item", "GPT-6.2 Sol"),
            ("source-needed", "read_targeted_source", "GPT-6.2 Sol"),
            ("difficult-reading", "inspect_competing_evidence", "GPT-6.2 Astra"),
            ("bulk-intake", "prepare_local_drafts", "GPT-6.2 Sol"),
        ]:
            with self.subTest(state=state):
                result = self.route(state)
                self.assertEqual((result["action"], result["model"]), (action, model))

    def test_documented_disagreement_and_missing_source_stay_with_codex(self):
        for state, action in [
            ("documented-conflict", "cite_both_and_keep_decision_open"),
            ("missing-source", "cite_gap_and_name_resolver"),
        ]:
            with self.subTest(state=state):
                result = self.route(state, "--material", "--independent-useful")
                self.assertEqual(result["action"], action)
                self.assertNotIn("proposed_reviewer", result)

    def test_only_material_independently_resolvable_ambiguity_prompts_for_approval(
        self,
    ):
        for flags in [(), ("--material",), ("--independent-useful",)]:
            with self.subTest(flags=flags):
                self.assertEqual(
                    self.route("competing-readings", *flags)["action"],
                    "inspect_competing_evidence",
                )
        result = self.route("competing-readings", "--material", "--independent-useful")
        self.assertEqual(result["action"], "ask_for_specific_handoff")
        self.assertEqual(result["proposed_reviewer"], "Claude Opus 5.5")
        self.assertEqual(
            (result["reviewer_model_id"], result["reviewer_effort"]),
            ("claude-opus-5-5", "high"),
        )
        alt = result["optional_reviewer"]
        self.assertEqual((alt["model_id"], alt["effort"]), ("claude-fable-5-2", "high"))
        self.assertIn("explicitly approved", alt["condition"])
        self.assertIn("before launch", result["approval"])
