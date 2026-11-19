# DrawingDesk standard operating procedure

Use this workflow when a new construction drawing set arrives. A full-set request owns every registered trade through the final check. An explicitly limited assignment ends with the named trades and reports remaining project coverage.

For questions about an existing set, query the current verified readings first. Once they answer every part of the question, cite the sheet and physical page and stop. See section 5 for counts, comparisons and source gaps.

## Model routing

**Codex owns the task and the final answer.** Reuse a current source-verified answer, cite it and stop. Look up an ordinary question directly. The optional `route` command explains a decision or tests this policy; routine questions skip that extra call.

| Evidence at hand | Who handles it | Action |
|---|---|---|
| Verified reading for the requested item, issue and field | Codex · GPT-6.2 Sol, high effort | Give the value, citation and any open decision that affects it. Stop. |
| Several plausible items | Codex · Sol, high | Ask one identifying question. |
| Unchecked fact or new page | Codex · Sol, high | Read the smallest source region or record that resolves it. Include headers, units or surrounding correspondence when needed. Save the check through the project's existing procedure. |
| Difficult visual association, revision or source interpretation | Codex · GPT-6.2 Astra, high effort | Compare the specific originals and record what each establishes. |
| Required source is missing, or the originals clearly disagree | Codex | Cite the gap or both readings, preserve the open decision and identify the designer, owner or other responsible party. |
| Two credible interpretations remain **after** a source check, the difference affects a decision, and an independent reader could distinguish them | Codex proposes Claude Code · Opus 5.5, high effort | Ask the user before opening a visible Claude session. A second opinion is limited to the disputed evidence. |
| Bulk intake | Codex · Sol, high, using native extraction first | Gemini 3.8 Flash is a candidate for a separately approved benchmark on synthetic or otherwise authorized material. Adoption needs an approved visible route and a demonstrated time, accuracy or usage benefit. Production routing stays with Codex. |

**Effort and availability.** Use high effort on every model route, including ordinary Codex lookups and any separately authorized benchmark. Keep the verified lookup to one call when sufficient. Choose GPT-6.2 Sol high for ordinary work, GPT-6.2 Astra high for a difficult reading, and Claude Opus 5.5 high for an approved independent review. Use Claude Fable 5.2 high only if the account offers it and the user explicitly approves that model and its usage credits for this assignment. Claude Code Pro uses pay-as-you-go credits for Fable. If the requested model is unavailable, return to Codex and report it; a different paid model needs its own approval. The routing helper recommends settings; the calling session must select them.

**Claude handoff.** State the exact question, the decision it affects, why an independent reading helps, the proposed model, and expected Claude Pro usage (for example, one visible session reading two cropped details). Obtain explicit approval for that assignment. An earlier setup approval or a business approval gate supplies no authority to delegate. An explicit request for that exact Claude task counts once. If approval is absent or declined, Codex continues the available local work.

After approval, write one uniquely named local handoff with the objective, permitted evidence and edits, project rules, unique result path and completion criteria. Use the workstation's approved visible interactive Claude Code subscription launcher. The user handles terminal prompts. Codex reads the saved result, checks its sources and reports the final disposition. SharePoint stays read/copy-only during the handoff. Email remains subject to finished-package approval. Hidden agents, fanout and automatic provider calls are excluded. On the configured Windows workstation, use the local `open-claude-handoff.py --project PROJECT --handoff ABSOLUTE_HANDOFF_FILE` launcher after approval. The local launcher defaults to `claude-opus-5-5 --effort high`; select `--model claude-fable-5-2` only for an approved Fable assignment. Codex retains the final answer even when the reviewer disagrees.

**DrawingDesk example.** When a plan label and the scheduled capacity have both been verified and disagree, return both with the open sizing decision. If a leader could instead belong to either of two units and that distinction changes pricing, check the crop and schedule locally. Ask about one independent Claude reading only if the ambiguity survives that check.

Dry-run examples: `python drawingdesk.py route verified`, `python drawingdesk.py route documented-conflict --material --independent-useful`, and `python drawingdesk.py route competing-readings --material --independent-useful`.

## 1. Register the set and make it discoverable

Give each building a distinct, memorable job name. Create a local intake with `init` and a manifest listing each PDF, issue and physical page in order. Record the printed sheet number and title separately from the unique package/page ID. Assign a page from another discipline to its actual trade. Keep duplicates and prior issues. Register a revised delivery under a new issue identity; a separate intake and job name may be used. Preserve earlier ledgers and link the new issue from the job index.

The engine copies source PDFs locally, fingerprints them and registers the intake name in the user's local catalog. From another directory, use `find` followed by `--job "Job name"`. Add a short entry in the workstation's jobs map and the building's entry file linking to START HERE and verified lookup. An existing compatible intake can use `link`.

## 2. Map and extract one page at a time

Run `resume TRADE` first. Reuse ready pages and current seals. Inspect interrupted JSONL before continuing. For a new page, `prepare --page ID` produces an unsealed text/annotation draft and a rendered page. Review the **original PDF at readable scale**. Use focused crops or OCR for small, outlined or scanned text. Check orientation against the original and save coordinates in displayed PDF points from the top left.

Map every physical page and its content areas. Inventory named views, general-note blocks, keynote definitions, placed keynotes, legends, schedules, table headers and continuations, details, revisions and scope limits. Use an explicit relation from each confirmed placed callout to its definition. Keep graphic examples separate from placed items. Preserve uncertainty about a leader, room or graphic association. Keep one general note per record when reviewed. Spreadsheet-style tables retain row identity, column headings, units, blanks, dashes, duplicate marks, merged cells, qualifications and footnotes.

Write `regions.jsonl` and `records.jsonl` under `packets/TRADE/pages/PAGE_ID/`. A region has `region_id`, `page_id`, `heading` and a four-point `box`. A record has `record_id`, `region_id`, `kind`, `label`, source `text`, `box`, named `fields`, `targets` and `status: extracted_unverified`. IDs begin with the page ID and slash. Each target has `relation` and `target`. An unresolved printed reference is a valid target. Keep the source hash, issue and physical page attached through the register.

Run `finish-page --page ID` after checking the draft and closing the page files. Use a separate `--gap "specific gap"` for every substantive unreadable or missing area. Finish the readable portions first. A partial receipt gives coverage with a concrete source limitation. Stage later amendments and preserve the prior files before updating a sealed packet.

## 3. Seal, import and continue

Finish every assigned page in the active trade. Save its actual ready/partial/outstanding counts, partial sheet numbers and pages, material open items and a copy-ready full-set recovery line in `packets/TRADE/HANDOFF.md`. Run `handoff TRADE`, reopen the handoff and confirm `resume TRADE` shows a current seal. Run `coordinate`, reconcile open references against available sources and record the remaining gaps and responsible party in a local dated findings note. Advance to the next unfinished trade in the same chat.

For a full set, run `coordinate --require-complete`. It requires complete physical-page coverage, a current seal for every registered trade and matching database record/region counts. `index` refreshes the map from source headings and mapped regions while preserving the separate review ledger. Inspect the map for overlooked note and schedule blocks, including those in title-block margins and raster underlays. Add missing areas to the durable packet using the amendment procedure. Reimport and reindex.

## 4. Verify frequently used schedules first

Set the project priorities from the received drawings. Common starting points are doors and hardware, lighting fixtures and contactors, RTUs and fans, plumbing fixtures, columns, base plates, and spread/wall footings. Identify each printed schedule, continuation, physical row or grid location, column and associated qualification **from the drawing**. Put the planned cells in the local review plan documented in the README. Include notes and footnotes that control the answer.

For every planned field, compare the intake reading with the source cell and surrounding headers. Use the correct issue and an image at sufficient resolution. Record the **printed value**, source hash and source rectangle. A blank cell, dash, merged supplier assignment and unavailable design decision are different observations. Repeated marks have separate physical row keys. Keep graphical coordinates and written dimensions separate.

Append a verification event using `record`. Choose `confirmed`, `corrected`, `added` or `open`. Give the reason, method, old record ID if one exists and the exact source location. A confirmed value must agree with the previous reading. Later checks point to their predecessor; the history retains each value. A corrected transcription never silently resolves a conflict between drawings.

Run `check --plan REVIEW_PLAN.json` for final acceptance. Report the page denominator, trade seals, high-use field totals, confirmed/corrected/added/open results and findings. Describe what still awaits question-driven review. The initial map, page receipt and successful import establish different things from a source-verified field.

## 5. Answer subsequent questions

Use a known job alias directly. Cite the issue, printed sheet and physical PDF page. Stop once the evidence covers the question.

| Question | First command | What to check |
|---|---|---|
| One named item | `item "mark or name" --job JOB` | Retrieve the requested fields and applicable open decisions together. Keep duplicate rows and source issues distinct. |
| Rough name, spelling or description | `search "words" --job JOB` or `browse --job JOB` | Search the full item-and-room wording once. Answer directly from a clear verified payload and its citations. For an ambiguous identity, ask the returned question before giving values. Keep open decisions open. |
| Schedule count or comparison | `schedule "Table scope" --job JOB --by FIELD --compare FIELD` | Supply `--plan FILE` for a new intake using a separate source-based row plan. Establish reviewed row coverage before giving a total. |
| One known field | `lookup --job JOB --row KEY --field FIELD` | Use the current reading and its units. |
| Which item or room a callout belongs to | `callouts --job JOB --record-id ID --relation RELATION` | Check the specific relationship requested. |

Open the mapped source only for a needed missing, unclear, conflicting or stale fact. Save the new check with its reasoning and read it back. Repeated lookups of a current reading need no new event.

### Callout relationships

For a question about what a mapped callout belongs to, query `callouts` (or `lookup --relation`) first. Specify the relationship the answer needs: `item`, `room`, `schedule`, `definition`, `detail` or `view`. The same callout can have a verified schedule link and an unchecked room link.

A location, a nearby label or an automatically resolved extraction link is a search lead. The lookup displays **mapped—relationship unverified** until there is a current, source-checked event for that particular association. This flag is computed from existing records when queried. It creates no obligation to inspect every sheet. An exact record ID can be used for any mapped annotation, including a callout originally captured as plain text. Ordinary candidate search skips legend and schedule examples.

For an unchecked association needed to answer a question, use its cited crop and inspect the actual leader, room boundaries, legend and relevant target. A current earlier visual check that already establishes the same association may be reused by event ID. Keep a purely inferred match unverified. Save the checked association with `record-link` and read it back by record ID and relation. Include both ends, the source hash, crop bounds, method and reason. If the source cannot settle it, save an unclear finding with the specific gap. Reuse the saved outcome on later questions; reopen only for changed evidence or a different claim. An association can be verified while the design decision remains open.

## Fresh-chat acceptance

Start from the workstation's normal project entry point. Ask a question using only the job name and ordinary construction terminology. Supply no folder path, database key, answer or prior chat. Require the issue, sheet, physical PDF page and verified event or record. Compare the returned evidence with the local ledger. Record whether the run used the discoverable job route. A direct CLI smoke test and a real independent chat are separate checks.
