# DrawingDesk release history

## Unreleased

- **Polygonal cropping and reviewer red-polygon layer.** Added `--polygon` support to `crop` with an automatic 5% margin and outside white-out step. Added polygon geometry validation to ledger facts and an interactive SVG red-polygon reviewer candidate layer to `Page map.html`.

- All model routes now specify high effort, including Sol and Astra. Independent review defaults to Opus 5.5 high, with Fable 5.2 high conditional on account access and assignment-specific usage-credit approval.

- Codex-led model-routing SOP and offline `route` command. Verified lookups stay local. Material unresolved interpretations can trigger an assignment-specific approval request for visible Claude review.

## 0.3.0 · 2026-11-19

- A clear cross-trade search match now includes the verified row, field events, issue and page on the first call. Linked and same-item open decisions stay visible. Requested fields missing from the ledger remain unverified.
- Competing items, duplicate schedule rows and revisions produce a clarification question before any values are given. The comparison uses all matching identities, including candidates outside the display limit. Source-only candidates remain navigation leads.
- The local search window now displays the same answer or clarification inline.

## 0.2.1 · 2026-11-19

- Approximate search now combines the equipment description and serving-room wording from the same reviewed row. Added common served-area field names and the “hot water tank” alias. A quantity question can supply the whole item phrase.
- Added regression coverage for misspelled full phrases, two similar items in different rooms, and exact numeric constraints. Chat search and the local browser share the fix.

## 0.2.0 · 2026-11-19

- **Agent setup.** Added a repeatable virtual-environment installer and synthetic test run. New intakes include an agent entry point, start page and SOP snapshot. Windows intakes also get a local search launcher.
- **Verified-first answers.** Added single-read named-item lookup across trades, printed labels, grouped marks, prior issues and supported cooling-capacity conversions. Schedule comparisons check the reviewed row census and return material differences and open decisions.
- **Approximate search.** Added suggestions for rough names, misspellings, abbreviations and partial marks, with issue and trade filters. Exact verified hits retain their fast path. Added a local browser search box using the same ranking as chat.
- **Callout relationships.** Added on-demand status for a specific mapped callout and a command to save verified or unclear associations. Extraction links remain distinct from individually checked relationships.
- **Machine-readable CLI.** Switched to the current PyMuPDF import with a legacy fallback and added a subprocess test that requires clean JSON output outside the checkout.
- **Maintenance.** Consolidated JSONL loading, compact value serialization and linked open-decision lookup. Distinct physical rows and drawing issues retain their identities. Expanded synthetic regression tests cover lookup, search, callouts, open decisions, coverage and changed sources.

## Initial release · 2026-11-18

Local PDF registration, resumable trade intake, strict coverage checks, source maps, high-use review plans and the append-only verification ledger. See commit `6cdb1fe`.
