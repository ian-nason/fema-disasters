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
