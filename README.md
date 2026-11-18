# DrawingDesk

A local workflow engine for construction drawings. Register each physical PDF page once, map the evidence, verify frequently used schedules and keep a cited correction history. Find a job by its name from any directory. New drawing sets follow [SOP.md](SOP.md).

**What it does.** DrawingDesk copies and fingerprints local PDFs, prepares unsealed page drafts from PDF text and annotations, validates trade packets, rebuilds a searchable SQLite intake, generates a page map and maintains a separate append-only verification ledger. A source reviewer checks the drawing geometry, OCR, row/column associations, symbols and design conflicts. The final high-use check tests the actual fields listed in a source-based review plan.

## Install

Python 3.11 or newer. Clone this repository and install the dependencies in a virtual environment using `python -m pip install -r requirements.txt`. Run `python drawingdesk.py --help`. Commands below assume the repository is the working directory. Absolute paths to the script work from another directory.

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
