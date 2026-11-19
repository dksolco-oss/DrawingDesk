# DrawingDesk agent entry

1. On a fresh checkout, follow [setup in the README](README.md#set-up-a-fresh-checkout). Run the setup command and wait for its tests to pass. Use the virtual-environment interpreter it prints.
2. For “process this drawing set,” follow the [standard operating procedure](SOP.md) through registration, page review, trade handoff, import, high-use source checks and full-set acceptance. The [README](README.md) provides executable commands and JSON examples.
3. For an existing job, start with [the SOP’s question-routing table](SOP.md#5-answer-subsequent-questions). For approximate wording, use the complete phrase with `search`. Use its first-call verified answer when present. Ask the returned question when multiple identities fit. Stop once the saved evidence answers the request. Inspect the source and save a new event only for evidence the answer still needs.
   Follow [model routing](SOP.md#model-routing) for model selection and visible handoffs. Codex answers verified lookups directly. A material interpretation conflict requires assignment-specific user approval before any Claude handoff.
4. Keep private PDFs, job folders, catalogs, ledgers, review plans and evidence images outside this checkout. Preserve physical pages, issues, duplicate printed marks and append-only review history.

New workstations discover jobs through a local alias and a pointer in the normal workspace entry file. New intakes have their own agent entry and local SOP.
