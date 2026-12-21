# fema-disasters

Build pipeline for **[Nason/fema-disasters-database](https://huggingface.co/datasets/Nason/fema-disasters-database)**:
the complete OpenFEMA **Disaster Declarations Summaries v2** dataset as one
queryable DuckDB (`fema_disasters.duckdb`).

**Scope:** every federally declared disaster since 1953 at the source grain of
one row per designated area per declaration (70,702 rows, 5,299 disasters in the
2026-12-21 snapshot). Individual-assistance records, NFIP, grants and PA project
data are deliberately **out of scope**.

**Caveat:** a disaster *declaration* is an administrative designation under the
Stafford Act — neither a hazard catalog nor a loss estimate. `fy_declared` is the
federal **fiscal** year (Oct–Sep), so December 2026 declarations carry
`fy_declared = 2027`.

## Tables

| table | rows | grain |
|---|---|---|
| `declaration_designations` | 70,702 | canonical: one designated area per declaration, all 29 source fields, PK = source `id` |
| `disasters` | 5,299 | one per `disaster_number`; fields proven consistent within the number; `*_declared_any` program aggregates |
| `disaster_geographies` | 70,702 | every designation with `geography_type` + validated `county_geoid` |
| `disaster_county_summary` | view | per county: `COUNT(DISTINCT disaster_number)`, not designation rows |
| `qa_impossible_orderings`, `qa_disaster_field_conflicts` | 2, 0 | QA reports (nothing silently rewritten) |
| `snapshot` | 15 | provenance of this snapshot |

See [DICTIONARY.md](DICTIONARY.md) for every column.

## Source and snapshot model

* Endpoint: `https://www.fema.gov/api/open/v2/DisasterDeclarationsSummaries`
  (OpenFEMA v2; documented full-file JSONL distribution used for extraction).
* A build consumes **one reconciled snapshot**: the endpoint's `$inlinecount`
  record count is captured before and after the full-file download and must
  match the downloaded record count; an independent `$orderby=id` paginated pull
  must reproduce the exact id set and the distinct-disaster counts by state and
  declaration type (no pagination gaps). A count that keeps moving means the
  snapshot is incomplete and is not published.
* Each release **replaces** the database from the new snapshot; nothing is
  appended across snapshots.

Build gates (A: pinned file identity; B: structure; C: count/strata
reconciliation against the live source; D: DuckDB equals the independent Python
scan) are documented at the top of [build_database.py](build_database.py).
QA policy: impossible date orderings and within-disaster field conflicts are
*reported* in QA tables, never silently fixed, and the `disasters` table NULLs a
conflicted field rather than keeping an arbitrary first row.

## Rebuild

```bash
# 1. extract a fresh snapshot (counts + full-file JSONL + catalog metadata)
python build_database.py --download --workdir source/

# 2. pin the new snapshot identity in build_database.py (SNAPSHOT dict), then
python build_database.py --jsonl source/DisasterDeclarationsSummaries.jsonl \
    --paginated source/paginated_select_pull.json \
    --out data/fema_disasters.duckdb --validation-out evidence/validation.json
pytest tests/ -q
```

## check-source (daily cadence; no scheduler installed)

```bash
python tools/check_source.py   # exit 0 unchanged / 1 changed / 2 inaccessible
```

The source refreshes roughly daily shortly after 03:00 UTC, so a **daily** check
is the intended cadence. This repository installs no scheduler; run the command
manually or from a scheduler you already operate. A `changed-payload` result
means a new source snapshot exists and a rebuild (full replacement) will pick it
up.

## Dates, kept distinct

source refresh (`snapshot.source_last_dataset_refresh`, per-row `last_refresh`)
≠ declaration/incident dates (historical facts) ≠ retrieval
(`snapshot.extraction_*_utc`) ≠ build (`_metadata.built_at`) ≠ release revision
(`evidence/release-manifest.json`).

## Rights

OpenFEMA data are U.S. government works. Use is subject to the OpenFEMA terms
(https://www.fema.gov/about/openfema/terms-conditions): data are provided for
statistical research/reporting, must not be used to reidentify individuals (not
applicable to this aggregate, area-level administrative dataset) nor for
individual-rights or benefit determinations. Required acknowledgment:

> This product uses the Federal Emergency Management Agency's OpenFEMA API, but
> is not endorsed by FEMA. The Federal Government or FEMA cannot vouch for the
> data or analyses derived from these data after the data have been retrieved
> from the Agency's website(s).

Note: the terms page itself sometimes returns HTTP 403 to non-browser clients
while the data API serves normally; the terms text used here was retrieved from
the live page (last updated 2025-01-22) on 2026-12-20.
