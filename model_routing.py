"""Offline model-routing advice. All final answers and handoff decisions stay with the lead."""

from __future__ import annotations

import json

EVIDENCE = (
    "verified",
    "item-ambiguous",
    "source-needed",
    "difficult-reading",
    "missing-source",
    "documented-conflict",
    "competing-readings",
    "bulk-intake",
)


def recommend(
    evidence: str, *, material: bool = False, independent_useful: bool = False
) -> dict:
    if evidence not in EVIDENCE:
        raise ValueError(f"Unknown evidence state: {evidence}")
    route = {
        "lead": "Codex",
        "model": "GPT-6.2 Sol",
        "effort": "low",
        "action": "answer_and_stop",
        "external_session": "none",
    }
    if evidence == "item-ambiguous":
        route["action"] = "ask_which_item"
    elif evidence in {"source-needed", "bulk-intake"}:
        route.update(
            effort="medium",
            action="read_targeted_source"
            if evidence == "source-needed"
            else "prepare_local_drafts",
        )
    elif evidence == "missing-source":
        route["action"] = "cite_gap_and_name_resolver"
    elif evidence == "documented-conflict":
        route["action"] = "cite_both_and_keep_decision_open"
    elif evidence in {"difficult-reading", "competing-readings"}:
        route.update(
            model="GPT-6.2 Astra", effort="high", action="inspect_competing_evidence"
        )
        if evidence == "competing-readings" and material and independent_useful:
            route.update(
                action="ask_for_specific_handoff",
                proposed_reviewer="Claude Opus",
                approval="explicit approval for this assignment before launch",
            )
    return route


def add_command(commands):
    cmd = commands.add_parser(
        "route", help="Show a routing recommendation without opening a model session"
    )
    cmd.add_argument("evidence", choices=EVIDENCE)
    cmd.add_argument(
        "--material",
        action="store_true",
        help="Resolution could affect a project decision",
    )
    cmd.add_argument(
        "--independent-useful",
        action="store_true",
        help="After a local source check, an independent reading could distinguish the alternatives",
    )


def print_route(args):
    print(
        json.dumps(
            recommend(
                args.evidence,
                material=args.material,
                independent_useful=args.independent_useful,
            )
        )
    )
