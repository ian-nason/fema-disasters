# fema_disasters.duckdb — data dictionary

Snapshot of the complete **OpenFEMA Disaster Declarations Summaries v2** dataset
(every designated area within every federally declared disaster since 1953),
taken 2026-12-26 UTC. 70,707 designation rows; 5,299 distinct disasters.

**Caveat (read first):** a disaster *declaration* is an administrative
designation under the Stafford Act. It is **not a hazard catalog and not a loss
estimate**: areas without a designation may still have been hit, declaration
practice has changed over the decades, and nothing here measures damage
magnitude. Individual-assistance records, NFIP, grants and PA project data are
deliberately out of scope.

**Date concepts, kept distinct**

| concept | where |
|---|---|
| source refresh | `snapshot.source_last_dataset_refresh` (2026-12-26T17:06:05.190Z) and per-row `last_refresh` |
| declaration / incident dates | `declaration_date`, `incident_begin_date`, `incident_end_date`, ... (the historical facts) |
| retrieval (extraction window) | `snapshot.extraction_start_utc` .. `extraction_end_utc` (2026-12-26T17:23:22Z .. 17:23:38Z) |
| build | `_metadata.built_at` |
| revision | the Hugging Face release revision in `release-manifest.json` |

All timestamps are stored as UTC `TIMESTAMP`; the declaration/incident dates are
midnight-UTC timestamps carrying date-level information.

## `declaration_designations` — canonical table (70,707 rows, PK `id`)

One row per **designated area within a declared disaster** (the source grain).
All 29 source fields are preserved; names are snake_case of the source field
(source name in parentheses). The primary key is the source `id` (a UUID) —
**not** `disaster_number`, which repeats across designated areas.

| column | type | source field | notes |
|---|---|---|---|
| `fema_declaration_string` | VARCHAR | femaDeclarationString | e.g. `DR-4781-CA` |
| `disaster_number` | INTEGER | disasterNumber | sequential disaster id; repeats per designated area |
| `state` | VARCHAR | state | USPS code, incl. territories and freely associated states |
| `declaration_type` | VARCHAR | declarationType | `DR` (major disaster), `EM` (emergency), `FM` (fire management) |
| `declaration_date` | TIMESTAMP | declarationDate | date the disaster was declared |
| `fy_declared` | SMALLINT | fyDeclared | **federal fiscal year** (Oct–Sep): December 2026 declarations carry `fy_declared = 2027`. Never treat as calendar year. |
| `incident_type` | VARCHAR | incidentType | 28 values (Severe Storm, Hurricane, Flood, Fire, Biological, ...) |
| `declaration_title` | VARCHAR | declarationTitle | free-text title |
| `ih_program_declared` | BOOLEAN | ihProgramDeclared | Individual & Households program declared *for this designated area* |
| `ia_program_declared` | BOOLEAN | iaProgramDeclared | Individual Assistance program (legacy flag) |
| `pa_program_declared` | BOOLEAN | paProgramDeclared | Public Assistance program |
| `hm_program_declared` | BOOLEAN | hmProgramDeclared | Hazard Mitigation program |
| `incident_begin_date` | TIMESTAMP | incidentBeginDate | |
| `incident_end_date` | TIMESTAMP | incidentEndDate | NULL = ongoing / no end recorded (616 rows) |
| `disaster_closeout_date` | TIMESTAMP | disasterCloseoutDate | NULL until administrative closeout (17,816 rows NULL) |
| `tribal_request` | BOOLEAN | tribalRequest | declaration requested by a tribal nation |
| `fips_state_code` | VARCHAR | fipsStateCode | 2-digit string, leading zeros preserved |
| `fips_county_code` | VARCHAR | fipsCountyCode | 3-digit string; `000` = not a county-level designation |
| `place_code` | VARCHAR | placeCode | FEMA place code (mostly `99` + county FIPS) |
| `designated_area` | VARCHAR | designatedArea | name of the designated area (`Statewide`, county, reservation, ...) |
| `declaration_request_number` | VARCHAR | declarationRequestNumber | |
| `declaration_request_date` | TIMESTAMP | declarationRequestDate | NULL in 10 rows |
| `last_ia_filing_date` | TIMESTAMP | lastIAFilingDate | deadline for IA filings; NULL in 50,808 rows |
| `incident_id` | VARCHAR | incidentId | groups declarations arising from one incident |
| `region` | SMALLINT | region | FEMA region 1–10 |
| `designated_incident_types` | VARCHAR | designatedIncidentTypes | comma-separated codes; NULL in 47,812 rows (newer field) |
| `last_refresh` | TIMESTAMP | lastRefresh | when FEMA last refreshed this row |
| `hash` | VARCHAR | hash | FEMA's row hash |
| `id` | VARCHAR | id | **primary key** (source UUID) |

## `disasters` — one row per disaster (5,299 rows)

Grain: `disaster_number`. Every declaration-level column was **proven constant
across the disaster's designation rows at build time**; had any field conflicted
within a disaster number, that field would be NULL here and the conflict listed
in `qa_disaster_field_conflicts` (never resolved by picking an arbitrary row).
In this snapshot there are zero conflicts.

Columns: `disaster_number`, the 17 proven-consistent fields
(`fema_declaration_string`, `state`, `declaration_type`, `declaration_date`,
`fy_declared`, `incident_type`, `declaration_title`, `incident_begin_date`,
`incident_end_date`, `disaster_closeout_date`, `declaration_request_number`,
`declaration_request_date`, `last_ia_filing_date`, `incident_id`, `region`,
`designated_incident_types`, `tribal_request`), plus **aggregates over the
disaster's designation rows**:

| column | definition |
|---|---|
| `ih_program_declared_any` | `BOOL_OR(ih_program_declared)` — IH declared for *at least one* designated area |
| `ia_program_declared_any` | `BOOL_OR(ia_program_declared)` |
| `pa_program_declared_any` | `BOOL_OR(pa_program_declared)` |
| `hm_program_declared_any` | `BOOL_OR(hm_program_declared)` |
| `designation_count` | number of designation rows |

Event-level program flags are defined **only** as these aggregates; per-area
program availability lives in `declaration_designations`.

## `disaster_geographies` — every designation row, geography-classified (70,707 rows)

Columns: `id` (designation PK), `disaster_number`, `state`, `declaration_type`,
`declaration_date`, `fips_state_code`, `fips_county_code`, `place_code`,
`designated_area`, `tribal_request`, `geography_type`, `county_geoid`.

| `geography_type` | rows | meaning | `county_geoid` |
|---|---|---|---|
| `county` | 69,084 | county-level FIPS components present (county code 001–899) | `fips_state_code \|\| fips_county_code` (validated 5-digit string) |
| `statewide` | 464 | `designated_area = 'Statewide'`, county code `000` | NULL |
| `tribal_area` | 1,141 | county code `000` and a tribal-area name pattern (reservation, OTSA/TDSA/ANVSA/TJSA/SAIR, trust lands, ...) or `tribal_request` | NULL |
| `other_non_county` | 18 | county code `000`, no recognized pattern (e.g. `Aleutian Islands (Census Subarea)`, `Aur (County-equivalent)`, `Palau Island (State)`) | NULL |

Validation: a `county_geoid` exists **iff** `geography_type='county'`, always
matches `^[0-9]{5}$`, and is never built from placeholder county codes
(`000`/`999` — this snapshot contains no `999`). The statewide/tribal split of
county-code-`000` rows is a best-effort name-pattern classification; the
validated join key is `county_geoid`. GEOIDs in territories and freely
associated states (state FIPS 60, 64, 66, 68, 69, 70, 72, 78) are included and
may not appear in current Census county reference files.

## `disaster_county_summary` — view

Per `county_geoid`: `distinct_disasters = COUNT(DISTINCT disaster_number)` —
**not** the number of designation rows, which is also provided as
`designation_rows` and is larger wherever a county appears on multiple rows of
the same disaster set — plus first/last `declaration_date`. 3,266 counties.

## QA tables

* `qa_impossible_orderings` (2 rows): designation rows whose
  `incident_end_date < incident_begin_date` (disasters 2199, 2202) or
  `disaster_closeout_date < declaration_date` (none). The raw rows stay
  verbatim in `declaration_designations`; nothing is silently rewritten.
* `qa_disaster_field_conflicts` (0 rows): (disaster_number, field) pairs that
  were not constant within the disaster number; such fields are NULL in
  `disasters`.

## `snapshot` — provenance (key/value)

Extraction window (UTC), endpoint `$inlinecount` before/after the download
(both 70,707), full-file SHA-256 and byte size, source `lastDataSetRefresh`,
the required OpenFEMA acknowledgment, and the declaration-is-not-a-hazard-catalog
caveat.
