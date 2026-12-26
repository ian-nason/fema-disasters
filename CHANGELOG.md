# Changelog

### 0.1.2 (2026-12-26)

Snapshot refresh (REPLACE) to the 2026-12-26 edition: 70,707 designation rows,
5,299 distinct disasters (source lastDataSetRefresh 2026-12-26T17:06:05.190Z;
full-file SHA-256 32e31102...). Complete-record diff against the published
2026-12-23 snapshot (revision 50e1dfb2), matched by record `id` and by the
semantic key (disaster number, state, place code), with every changed column
reported per record:

- 70,701 ids unchanged with ZERO field-level changes;
- 6 ids added / 2 ids removed (net +4), all on DR-4966 (Colorado, Flood,
  declared 2026-12-01):
  - 2 designations re-issued under new ids with the SAME labels (Archuleta
    County, Rio Grande County). Changed columns, identical in both records:
    `ih_program_declared` false -> true; `incident_end_date` 2026-10-25 ->
    2026-11-05; `last_ia_filing_date` null -> 2027-01-30 (plus source
    bookkeeping `last_refresh`/`hash`);
  - 4 genuinely new county designations: Conejos, La Plata, Mineral and
    Montezuma Counties (public assistance declared on all four; individual/
    households program additionally on Conejos and La Plata).
- Geography classes: 69,084 county rows (+4), 1,141 tribal-area, 464 statewide
  and 18 other non-county rows, classified as before.

### 0.1.1 (2026-12-23) — description corrected 2026-12-26

Snapshot refresh (REPLACE) to the 2026-12-23 edition: 70,703 designation rows,
5,299 distinct disasters (source lastDataSetRefresh 2026-12-23T23:04:07.596Z;
full-file SHA-256 dc1163ab...). Complete-record diff against the published
2026-12-21 snapshot (revision d4568235):

- 70,662 ids unchanged with ZERO field-level changes;
- 41 ids added / 40 ids removed (net +1); the 40 removed ids pair with 40 added
  ids on the same disaster number, state and place code. The 2026-12-23
  snapshot reflected 25 tribal-area designations re-issued under renamed labels
  (e.g. "Turtle Mountain Indian Reservation" -> "Turtle Mountain Res. and
  Off-Res. TL (Also MT, SD)"), 15 Florida county designations on disaster 4955
  re-issued with a revised last individual-assistance filing date (December 26
  to January 9; labels retained), and one added county designation (Mobile
  County, AL on DR-4963).
- *Correction note (2026-12-26): this entry originally described all 40
  re-issued designations as tribal-area renames. A field-level comparison shows
  only 25 changed the area label; the other 15 changed `last_ia_filing_date`
  only. The database contents were and are correct; only this change
  description was wrong.*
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
