# DrawingDesk standard operating procedure

Use this workflow when a new construction drawing set arrives. A full-set request owns every registered trade through the final check. An explicitly limited assignment ends with the named trades and reports remaining project coverage.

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

1. Find the building through the local catalog or jobs map. Query the latest verified field first. Match the package, printed sheet, physical page, row, column and units. Read related open issues.
2. For an applicable current reading, answer directly and cite the sheet, physical PDF page and record or event ID. For a different issue, changed source, unresolved interpretation or unchecked claim, locate it in the map or intake database and open that source area.
3. Save each newly checked fact before answering. Store a general note separately; store each keynote placement with its view, coordinates and definition ID. For an exhaustive question, document the entire area searched and coverage achieved.
4. Query the event back. Cite the printed evidence and keep remaining design choices open. Takeoff, pricing and fabrication release require their own task-specific verification.

## Fresh-chat acceptance

Start from the workstation's normal project entry point. Ask a question using only the job name and ordinary construction terminology. Supply no folder path, database key, answer or prior chat. Require the issue, sheet, physical PDF page and verified event or record. Compare the returned evidence with the local ledger. Record whether the run used the discoverable job route. A direct CLI smoke test and a real independent chat are separate checks.
