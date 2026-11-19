# DrawingDesk

A local workflow engine for construction drawings. Register each physical PDF page once, map the evidence, verify frequently used schedules and keep a cited correction history. Find a job by its name from any directory. New drawing sets follow [SOP.md](SOP.md).

**What it does.** DrawingDesk copies and fingerprints local PDFs, prepares unsealed page drafts from PDF text and annotations, validates trade packets, rebuilds a searchable SQLite intake, generates a page map and maintains a separate append-only verification ledger. A source reviewer checks the drawing geometry, OCR, row/column associations, symbols and design conflicts. The final high-use check tests the actual fields listed in a source-based review plan.

For provider selection, escalation criteria and dry-run examples, follow [model routing](SOP.md#model-routing).

## Set up a fresh checkout

Prerequisites are private repository access, Git, and Python 3.11+ with venv and SQLite FTS5/JSON support. Setup creates or reuses the checkout's virtual environment, installs [requirements.txt](requirements.txt), and tests the engine with synthetic drawings and an isolated jobs catalog. Installation requires a Python package index or a local wheelhouse.

~~~text
git clone https://github.com/dksolco-oss/DrawingDesk.git
cd DrawingDesk
python setup_drawingdesk.py
~~~

On Windows you can use `py -3 setup_drawingdesk.py`. On macOS/Linux use `python3` if needed. Setup prints the interpreter and CLI paths. In the examples below, use `.venv/Scripts/python.exe` on Windows or `.venv/bin/python` on macOS/Linux for `python`. Run the examples from the checkout, or use the absolute CLI path from another directory. [Agent entry point](AGENTS.md) · [Standard SOP](SOP.md) · [Release history](CHANGELOG.md)

## Start a job

Create a private manifest beside your source PDF. List sheets in physical page order. An optional per-page `trade` overrides the package trade when a PDF contains another discipline's sheet.

~~~json
{
  "packages": [{
    "id": "mech-issue1",
    "issue": "Issue 1",
    "trade": "mechanical",
    "pdf": "equipment.pdf",
    "sheets": [{"sheet":"M-100", "title":"Equipment schedule"}]
  }]
}
~~~

~~~text
python drawingdesk.py init --job ../jobs/north-intake --manifest ../incoming/manifest.json --name "North Building"
python drawingdesk.py find North
python drawingdesk.py resume mechanical --job "North Building"
python drawingdesk.py prepare --page mech-issue1-p001 --job "North Building"
~~~

The new intake has its own AGENTS.md, START HERE.md and SOP snapshot. Windows intakes also receive a Search drawings.cmd launcher for use after indexing. On each workstation add a pointer to the engine SOP in the usual workspace entry file and a link to the intake in the building's jobs map.

Inspect the rendered page and the draft in the job's packet folder. Add the named regions, notes, links, structured rows and concrete gaps described in the SOP. A native-text draft cannot establish completeness of a graphic or raster table. When ready:

~~~text
python drawingdesk.py finish-page --page mech-issue1-p001 --job "North Building"
python drawingdesk.py handoff mechanical --job "North Building"
python drawingdesk.py coordinate --require-complete --job "North Building"
python drawingdesk.py index --job "North Building"
python drawingdesk.py map schedule --job "North Building"
~~~

For a documented partial, add `--gap "specific remaining source gap"` to finish-page. Repeat the packet and handoff steps for every trade. Coordinate imports the extracted JSONL into `project.sqlite`. Index creates or refreshes `Verification/verified.sqlite`. HTML page maps and Markdown change logs live in that same local verification folder.

## Verify and recall

Use the registered PDF hash from the map output and the source cell's displayed rectangle. Render the crop with `crop --page PAGE --box LEFT TOP RIGHT BOTTOM --job "North Building"`. Read the actual value, the associated heading and any footnotes. Then save a local JSON fact like this illustrative example with the real hash and coordinates:

~~~json
{
  "page_id":"mech-issue1-p001", "sha":"<registered SHA-256>",
  "scope":"equipment schedule", "row_key":"unit-a", "label":"UNIT-A", "field":"supply_cfm",
  "record_id":null, "box":[70,85,220,105],
  "reading":1250, "status":"added", "method":"Read source schedule cell",
  "reason":"Printed supply airflow for this unit", "prior_event":null
}
~~~

Use `record_id` and the field name of the original extracted record for a confirmation or correction. A newly observed claim can use a null original record. An optional `image` points to evidence under the local Verification folder. Use the latest `event` as `prior_event` for a subsequent check. An `open` event records what the supplied drawing cannot resolve. On an open event, an optional `applies_to` array links affected row keys on the same page, so future lookups include the open decision. The ledger distinguishes a confirmed reading from an added field, a corrected value and an open design decision.

~~~text
python drawingdesk.py record ../incoming/checked-fact.json --job "North Building"
python drawingdesk.py lookup --row unit-a --field supply_cfm --job "North Building"
python drawingdesk.py history --row unit-a --job "North Building"
~~~

The current lookup checks the registered source identity and returns sheet, physical PDF page, source rectangle, review method, event and reading. Use history for old values. A source revision needs its own identity. `index` preserves previous events. The per-user, local-only jobs directory defaults to `~/.drawingdesk/jobs.json`; set `DRAWINGDESK_CATALOG` to use another local index. For an existing compatible intake, use `link --name "Building name" --job PATH`.

## Named items across trades

Use `item "printed mark or name" --job JOB` for a single verified item. Select fields with `--fields` or narrow with `--trade`, `--issue`, `--scope` or `--page`. The output preserves the row key, printed label, event and issue for each reading. A verified hit takes one ledger query. An incomplete result may include up to 12 mapped candidates from the extraction for follow-up. Group membership uses explicit comma lists and unambiguous numeric tag continuations. A calculated cooling equivalent requires a current recorded unit basis. Use `schedule` for counts/comparisons and `callouts --relation` for an association that still needs a check.

## Search by an approximate name

Use `python drawingdesk.py search "recieving ofice" --job JOB` for ranked suggestions or `python drawingdesk.py browse --job JOB` for a local browser search box. Terms can be out of order, misspelled or partly typed. Use the full item-and-room phrase on the first search. The ranking can combine equipment descriptions and served-area fields from the same verified physical row, including everyday names such as “hot water tank.” Search compares marks, item names, room and equipment descriptions, table headings, and mapped drawing text. Common trade terms such as rooftop unit/RTU and water heater/WH are expanded for discovery. Numeric tokens must match. Use `--trade`, `--page`, `--issue`, `--scope` or `--limit` to narrow command-line search.

A single `search` invocation returns both candidates and a decision. For `verified` or `open`, use the included `answer` with its sheet/page, field event IDs and applicable unresolved decisions. Optional `--fields FIELD ...` asks for particular verified fields. For `ambiguous` or `confirm_match`, ask the returned `question` before selecting an item. For `mapped_only` or `needs_verification`, check the required source; for `no_match`, refine the description. The display limit affects the suggestion list, never the ambiguity check. The browser uses the same decision and displays a clear answer inline.

The ordinary `item` command attempts exact identity first and adds ranked suggestions on a miss. A suggestion identifies a possible record. A row with verified fields may still have an unresolved design decision. Inspect the candidate’s own row/record and issue before using a value. Mapped-only hits retain source coordinates for on-demand checks. The browser binds to a temporary port on the local computer while the command is running. Use Ctrl+C or close its console to stop it.

## Callouts on demand

Use a verified field directly for a schedule-value question. When the question asks what a callout refers to, use a relationship lookup:

~~~text
python drawingdesk.py callouts "UNIT-A" --job "North Building" --relation room
python drawingdesk.py lookup --job "North Building" --record-id mech-issue1-p001/r00002 --relation schedule
~~~

The response includes the physical page, source rectangle, per-relation status, prior checks and extracted candidate links. Search by label, text, page or exact record ID. A verified target ID or label can also locate the source callout. Generic source annotations are candidates; their inclusion alone does not establish that they are placed callouts. Use an exact record ID to inspect a legend, an ambiguous source classification or another mapped record. A zero-result search is not a completeness claim.

To save a relationship after checking the source image, provide a JSON file as in the example below. Replace sample values with the actual issue hashes and locations. Targets are intake record IDs, mapped region IDs or `event:<id>` for a current verified reading. Multiple targets may be supplied for the same relationship. Include a fresh target hash for each. Cite any current, earlier visual checks used as the basis in `evidence_events`.

~~~json
{"record_id":"mech-issue1-p001/r00002","sha":"<source SHA-256>","relation":"schedule",
 "outcome":"verified","targets":[{"id":"mech-issue1-p001/schedule-row-a","sha":"<target SHA-256>"}],
 "box":[65,80,235,113],"method":"Checked the leader and the matching schedule mark on the rendered sheet.",
 "reason":"The arrow ends at UNIT-A and the schedule carries the same mark.","evidence_events":[],"prior_event":null}
~~~

~~~text
python drawingdesk.py record-link checked-link.json --job "North Building"
python drawingdesk.py history --job "North Building" --row mech-issue1-p001/r00002
~~~

An unclear association uses `"outcome":"unclear"`, an empty targets list and the specific missing evidence. Use the latest relationship event as `prior_event` to update it. Each saved event is keyed to the exact callout and relationship; old readings are retained. An open design decision remains separate. Current relationship lookups validate the source and target anchors, issue fingerprints and cited review events.

## Full-set completion

Prepare a private `review-plan.json` from the printed tables. Each row uses the same stable key as its verification events. Set `fields` at table level or override for an individual row as `{"key":"unit-b","fields":["model","power_kw"]}`. Include separate note scopes where required. When the set genuinely contains no high-use schedules, give `"tables":[]` and a concrete `no_high_use_reason`.

~~~json
{"tables":[{"page_id":"mech-issue1-p001","sha":"<registered SHA-256>",
            "scope":"equipment schedule","rows":["unit-a"],"fields":["supply_cfm"]}]}
~~~

Run `python drawingdesk.py check --job "North Building" --plan ../incoming/review-plan.json`. The command writes `DRAWINGDESK STATUS.md` and verifies all registered pages and seals, imported counts, source fingerprints, mapped pages and planned fields, including explicit open decisions. It cannot detect a schedule someone omitted from the plan; inspect the original set when constructing the plan.

## Run the tests

`python -B -m unittest discover -s tests` runs the packet/resume tests and a complete synthetic-PDF intake, including failed incomplete coverage, verified lookup from a job name, corrections, stale-write rejection and changed-source protection.

Keep job folders, source PDFs, evidence images, manifests, records, databases, local job aliases and client-specific test results outside this software repository.
