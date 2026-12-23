# Changelog

### 0.1.1 (2026-12-23)

Snapshot refresh (REPLACE) to the 2026-12-23 edition: 70,703 designation rows,
5,299 distinct disasters (source lastDataSetRefresh 2026-12-23T23:04:07.596Z;
full-file SHA-256 dc1163ab...). Complete-record diff against the published
2026-12-21 snapshot (revision d4568235):

- 70,662 ids unchanged with ZERO field-level changes;
- 41 ids added / 40 ids removed (net +1). All 40 removed ids are tribal-area
  designations re-issued under new ids with RENAMED labels (e.g. "Turtle
  Mountain Indian Reservation" -> "Turtle Mountain Res. and Off-Res. TL
  (Also MT, SD)"; same disaster number, place code and state); the one
  genuinely new designation is Mobile County, AL on DR-4963.
- At the (disaster, place, state, label) grain that is 26 new / 25 displaced
  combinations; the net +1 record count alone understates the revision.
- The tribal-area classifier now recognizes FEMA's new abbreviations
  ("... Res. and Off-Res. TL", "... Off-Res. Trust Land", "... ORTL"), keeping
  the 1,141 tribal-area rows classified as before (18 other-non-county rows,
  unchanged semantics; Mobile County joins the county class).

## Changelog

### 0.1.0 (2026-12-21)

Initial release. Complete OpenFEMA Disaster Declarations Summaries v2 snapshot
of 2026-12-21 (70,702 designation rows, 5,299 disasters; source
lastDataSetRefresh 2026-12-21T03:05:13.093Z), extracted from the documented
full-file JSONL distribution and reconciled against the live endpoint count
before/after extraction and an independent `$orderby=id` paginated pull.
Tables: `declaration_designations` (canonical, PK = source `id`), `disasters`
(proven-consistent fields + `*_declared_any` aggregates), `disaster_geographies`
(validated county GEOIDs; statewide/tribal/other kept and typed),
`disaster_county_summary` view (distinct disasters, not rows), QA tables
(2 impossible date orderings reported verbatim; 0 field conflicts), `snapshot`
provenance. Snapshot model: each release replaces the database in full.
