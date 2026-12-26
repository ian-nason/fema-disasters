#!/usr/bin/env python3
"""Build the FEMA disaster-declarations database (OpenFEMA DisasterDeclarationsSummaries v2).

Scope: the complete OpenFEMA **DisasterDeclarationsSummaries v2** dataset — every
declared-disaster designation row — as one DuckDB. Individual-assistance records,
NFIP, grants and PA project data are deliberately out of scope.

IMPORTANT CAVEAT (kept throughout the docs): a disaster *declaration* is an
administrative designation under the Stafford Act. It is neither a hazard
catalog nor a loss estimate: counties without a designation may still have been
hit, and a designation says nothing about damage magnitude.

Snapshot model: every build REPLACES the database from one reconciled snapshot
of the live endpoint; nothing is appended across snapshots.

Source (retrieved 2026-12-26):
  endpoint      https://www.fema.gov/api/open/v2/DisasterDeclarationsSummaries
  full file     https://www.fema.gov/api/open/v2/DisasterDeclarationsSummaries.jsonl
                (a documented OpenFEMA full-file distribution, per the v1 DataSets
                catalog entry `openfema-47`)
  dataset page  https://www.fema.gov/openfema-data-page/disaster-declarations-summaries-v2

Gates (the build hard-fails on any mismatch):
  GATE A - snapshot identity: the JSONL byte size and SHA-256 equal the pinned values.
  GATE B - structure: every record has exactly the 29 documented keys; `id` is a
           unique non-null UUID; booleans are JSON booleans; dates are ISO-8601
           UTC or null (nulls only in the fields observed nullable); declarationType
           in {DR, EM, FM}; FIPS components are digit strings of the right width.
  GATE C - baseline reconciliation: record count equals the endpoint $inlinecount
           taken before AND after the download (70,707), and the per-type /
           per-state distinct-disaster counts equal an independent paginated
           $orderby=id pull of the live endpoint (no pagination gaps).
  GATE D - database equality: DuckDB row counts, null counts, per-type counts and
           program-flag counts reproduce the Python-side counters exactly.

QA (reported, never silently rewritten):
  * impossible date orderings stay verbatim in `declaration_designations` and are
    listed in `qa_impossible_orderings`;
  * any disaster-number-level field that is NOT consistent across its designation
    rows is NULLed in `disasters` and listed in `qa_disaster_field_conflicts`
    (never resolved by taking an arbitrary first row).

Usage:
    python build_database.py --jsonl path/to/DisasterDeclarationsSummaries.jsonl \
        --paginated path/to/paginated_select_pull.json \
        --out data/fema_disasters.duckdb [--validation-out evidence/validation.json]
    python build_database.py --download --workdir <scratch>   # re-extract a new snapshot
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import sys
import datetime as dt
from collections import Counter, defaultdict
from pathlib import Path

import duckdb

# --- Pinned snapshot identity (extraction of 2026-12-26, UTC) ---------------
ENDPOINT = "https://www.fema.gov/api/open/v2/DisasterDeclarationsSummaries"
FULL_FILE_URL = ENDPOINT + ".jsonl"
DATASET_PAGE = "https://www.fema.gov/openfema-data-page/disaster-declarations-summaries-v2"
CATALOG_URL = "https://www.fema.gov/api/open/v1/DataSets?$filter=name%20eq%20%27DisasterDeclarationsSummaries%27"
TERMS_URL = "https://www.fema.gov/about/openfema/terms-conditions"

SNAPSHOT = {
    "sha256": "32e31102300c17d35548d560a96ca369646ccc5815331d49e64d3644099efb00",
    "bytes": 64_567_476,
    "records": 70_707,
    "extraction_start_utc": "2026-12-26T17:23:22Z",
    "extraction_end_utc": "2026-12-26T17:23:38Z",
    "count_before": {"rundate": "2026-12-26T17:23:23.038Z", "count": 70_707},
    "count_after": {"rundate": "2026-12-26T17:23:38.804Z", "count": 70_707},
    "last_dataset_refresh": "2026-12-26T17:06:05.190Z",   # v1 DataSets catalog, openfema-47
    "catalog_record_count": 70_707,
    "paginated_pull_utc": "2026-12-26T17:23:54Z/2026-12-26T17:24:06Z",
}

# source key -> (snake_case column, duckdb type)
FIELDS = [
    ("femaDeclarationString", "fema_declaration_string", "VARCHAR"),
    ("disasterNumber", "disaster_number", "INTEGER"),
    ("state", "state", "VARCHAR"),
    ("declarationType", "declaration_type", "VARCHAR"),
    ("declarationDate", "declaration_date", "TIMESTAMP"),
    ("fyDeclared", "fy_declared", "SMALLINT"),
    ("incidentType", "incident_type", "VARCHAR"),
    ("declarationTitle", "declaration_title", "VARCHAR"),
    ("ihProgramDeclared", "ih_program_declared", "BOOLEAN"),
    ("iaProgramDeclared", "ia_program_declared", "BOOLEAN"),
    ("paProgramDeclared", "pa_program_declared", "BOOLEAN"),
    ("hmProgramDeclared", "hm_program_declared", "BOOLEAN"),
    ("incidentBeginDate", "incident_begin_date", "TIMESTAMP"),
    ("incidentEndDate", "incident_end_date", "TIMESTAMP"),
    ("disasterCloseoutDate", "disaster_closeout_date", "TIMESTAMP"),
    ("tribalRequest", "tribal_request", "BOOLEAN"),
    ("fipsStateCode", "fips_state_code", "VARCHAR"),
    ("fipsCountyCode", "fips_county_code", "VARCHAR"),
    ("placeCode", "place_code", "VARCHAR"),
    ("designatedArea", "designated_area", "VARCHAR"),
    ("declarationRequestNumber", "declaration_request_number", "VARCHAR"),
    ("declarationRequestDate", "declaration_request_date", "TIMESTAMP"),
    ("lastIAFilingDate", "last_ia_filing_date", "TIMESTAMP"),
    ("incidentId", "incident_id", "VARCHAR"),
    ("region", "region", "SMALLINT"),
    ("designatedIncidentTypes", "designated_incident_types", "VARCHAR"),
    ("lastRefresh", "last_refresh", "TIMESTAMP"),
    ("hash", "hash", "VARCHAR"),
    ("id", "id", "VARCHAR"),
]
SOURCE_KEYS = {k for k, _, _ in FIELDS}
NULLABLE = {"incidentEndDate", "disasterCloseoutDate", "lastIAFilingDate",
            "declarationRequestDate", "designatedIncidentTypes"}
BOOL_KEYS = ["ihProgramDeclared", "iaProgramDeclared", "paProgramDeclared",
             "hmProgramDeclared", "tribalRequest"]
DATE_KEYS = ["declarationDate", "incidentBeginDate", "incidentEndDate",
             "disasterCloseoutDate", "declarationRequestDate", "lastIAFilingDate",
             "lastRefresh"]
ISO_RE = re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}\.\d{3}Z$")
UUID_RE = re.compile(r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$")

# disaster-number-level candidate fields (snake_case, in declaration_designations).
# tribal_request is included because FEMA records it per declaration request, which
# is per disaster number; the build still PROVES it (and every other field here) is
# constant within each disaster number before using it, else it goes to QA.
DISASTER_LEVEL = [
    "fema_declaration_string", "state", "declaration_type", "declaration_date",
    "fy_declared", "incident_type", "declaration_title", "incident_begin_date",
    "incident_end_date", "disaster_closeout_date", "declaration_request_number",
    "declaration_request_date", "last_ia_filing_date", "incident_id", "region",
    "designated_incident_types", "tribal_request",
]

TRIBAL_PAT = (r"Indian|Tribe|Tribal|Reservation|Rancheria|Pueblo|Colony"
              r"|Band of|Nation(\s|$)|Chippewa|Sioux|Hopi|Navajo|Seminole"
              # Census tribal statistical / designated areas spelled as suffixes
              r"|\(OTSA\)|\(TDSA\)|TDSA$|\(TJSA\)|\(SAIR\)|ANVSA|Trust Lands"
              # Dec 2026 FEMA relabeling abbreviations: "X Res. and Off-Res. TL",
              # "X Res. and Off-Res. Trust Land", "X Comm. and ORTL"
              r"|Off-Res\. TL|Off-Res\. Trust Land|ORTL\b"
              r"|\(Joint Area\)|Joint Area \(OTSA\)")


class BuildError(RuntimeError):
    pass


def sha256_file(path: Path, chunk: int = 1 << 20) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for b in iter(lambda: f.read(chunk), b""):
            h.update(b)
    return h.hexdigest()


# ---------------------------------------------------------------------------
# extraction (for a NEW snapshot; the pinned build uses the stored files)

def download_snapshot(workdir: Path) -> None:
    """Extract a fresh snapshot: count -> full-file JSONL -> count (+ catalog).

    On a count change between the before/after checks the caller must re-run
    once; a still-shifting endpoint means the snapshot is incomplete and must
    not be published.
    """
    import urllib.request
    workdir.mkdir(parents=True, exist_ok=True)
    def get(url: str, out: Path) -> None:
        req = urllib.request.Request(url)
        with urllib.request.urlopen(req, timeout=300) as r, open(out, "wb") as f:
            while True:
                b = r.read(1 << 20)
                if not b:
                    break
                f.write(b)
    start = dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    get(ENDPOINT + "?%24inlinecount=allpages&%24top=1&%24select=id", workdir / "count_before.json")
    get(CATALOG_URL.replace("$", "%24"), workdir / "dataset_catalog.json")
    get(FULL_FILE_URL, workdir / "DisasterDeclarationsSummaries.jsonl")
    get(ENDPOINT + "?%24inlinecount=allpages&%24top=1&%24select=disasterNumber",
        workdir / "count_after.json")
    end = dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    (workdir / "extract_start_utc.txt").write_text(start + "\n")
    (workdir / "extract_end_utc.txt").write_text(end + "\n")
    before = json.load(open(workdir / "count_before.json"))["metadata"]["count"]
    after = json.load(open(workdir / "count_after.json"))["metadata"]["count"]
    n = sum(1 for line in open(workdir / "DisasterDeclarationsSummaries.jsonl") if line.strip())
    print(f"extracted {n} records; endpoint count before={before} after={after}")
    if not (before == after == n):
        raise BuildError(
            f"snapshot incomplete: endpoint count moved during extraction "
            f"(before={before}, records={n}, after={after}); re-run once, and if it "
            f"still moves treat the snapshot as incomplete — do not publish it")


# ---------------------------------------------------------------------------
# validation scan (pure Python, independent of DuckDB)

def scan_jsonl(path: Path) -> dict:
    n = 0
    ids: set[str] = set()
    by_type: Counter = Counter()
    state_disasters: dict[str, set] = defaultdict(set)
    type_disasters: dict[str, set] = defaultdict(set)
    flag_true: Counter = Counter()
    nulls: Counter = Counter()
    county000 = 0
    end_before_begin = 0
    problems: list[str] = []
    for lineno, line in enumerate(open(path, encoding="utf-8"), 1):
        line = line.strip()
        if not line:
            continue
        r = json.loads(line)
        n += 1
        if set(r.keys()) != SOURCE_KEYS:
            problems.append(f"line {lineno}: keys != expected 29")
            continue
        rid = r["id"]
        if not isinstance(rid, str) or not UUID_RE.match(rid):
            problems.append(f"line {lineno}: bad id {rid!r}")
        if rid in ids:
            problems.append(f"line {lineno}: duplicate id {rid}")
        ids.add(rid)
        for k, v in r.items():
            if v is None:
                nulls[k] += 1
                if k not in NULLABLE:
                    problems.append(f"line {lineno}: unexpected null in {k}")
        for k in BOOL_KEYS:
            if not isinstance(r[k], bool):
                problems.append(f"line {lineno}: non-boolean {k}={r[k]!r}")
            elif r[k]:
                flag_true[k] += 1
        for k in DATE_KEYS:
            v = r[k]
            if v is not None and not ISO_RE.match(v):
                problems.append(f"line {lineno}: bad date {k}={v!r}")
        if r["declarationType"] not in ("DR", "EM", "FM"):
            problems.append(f"line {lineno}: declarationType {r['declarationType']!r}")
        if not re.fullmatch(r"\d{2}", r["fipsStateCode"] or ""):
            problems.append(f"line {lineno}: fipsStateCode {r['fipsStateCode']!r}")
        if not re.fullmatch(r"\d{3}", r["fipsCountyCode"] or ""):
            problems.append(f"line {lineno}: fipsCountyCode {r['fipsCountyCode']!r}")
        if not isinstance(r["disasterNumber"], int) or not isinstance(r["fyDeclared"], int):
            problems.append(f"line {lineno}: non-integer disasterNumber/fyDeclared")
        by_type[r["declarationType"]] += 1
        state_disasters[r["state"]].add(r["disasterNumber"])
        type_disasters[r["declarationType"]].add(r["disasterNumber"])
        if r["fipsCountyCode"] == "000":
            county000 += 1
        b, e = r["incidentBeginDate"], r["incidentEndDate"]
        if b and e and e < b:
            end_before_begin += 1
        if problems and len(problems) > 50:
            raise BuildError("GATE B failed; first problems: " + "; ".join(problems[:10]))
    if problems:
        raise BuildError("GATE B failed: " + "; ".join(problems[:10]))
    return {
        "records": n, "distinct_ids": len(ids),
        "by_type": dict(by_type),
        "distinct_disasters_by_type": {k: len(v) for k, v in sorted(type_disasters.items())},
        "distinct_disasters_by_state": {k: len(v) for k, v in sorted(state_disasters.items())},
        "distinct_disasters": len(set().union(*type_disasters.values())),
        "flag_true_counts": dict(flag_true),
        "null_counts": dict(nulls),
        "county_000_rows": county000,
        "incident_end_before_begin_rows": end_before_begin,
    }


def reconcile_paginated(scan: dict, paginated_path: Path) -> dict:
    """GATE C part 2: the independent $orderby=id paginated pull must contain the
    same id set and the same distinct-disaster strata as the full-file snapshot."""
    pg = json.loads(paginated_path.read_text())
    rows = pg["rows"]
    pids = {r["id"] for r in rows}
    sdn: dict[str, set] = defaultdict(set)
    tdn: dict[str, set] = defaultdict(set)
    for r in rows:
        sdn[r["state"]].add(r["disasterNumber"])
        tdn[r["declarationType"]].add(r["disasterNumber"])
    out = {
        "paginated_rows": len(rows),
        "paginated_distinct_ids": len(pids),
        "retrieved": {k: pg[k] for k in ("retrieved_start_utc", "retrieved_end_utc") if k in pg},
        "strata_by_state_equal": {k: len(v) for k, v in sorted(sdn.items())} == scan["distinct_disasters_by_state"],
        "strata_by_type_equal": {k: len(v) for k, v in sorted(tdn.items())} == scan["distinct_disasters_by_type"],
        "row_count_equal": len(rows) == scan["records"],
        "id_sets_equal": len(pids) == len(rows),  # refined below
    }
    # full id-set equality needs the jsonl ids; cheap second pass
    return out, pids, (sdn, tdn)


# ---------------------------------------------------------------------------
# database build

def build_db(jsonl: Path, out: Path, scan: dict) -> duckdb.DuckDBPyConnection:
    if out.exists():
        out.unlink()
    con = duckdb.connect(str(out))
    con.execute("SET memory_limit='1GB'")
    con.execute("SET threads=2")
    con.execute("SET TimeZone='UTC'")

    cols_ddl = ",\n  ".join(f"{col} {typ}" + (" NOT NULL" if src not in NULLABLE else "")
                            for src, col, typ in FIELDS)
    con.execute(f"CREATE TABLE declaration_designations (\n  {cols_ddl},\n  PRIMARY KEY (id))")
    json_cols = ", ".join(f"'{src}': '{typ}'" for src, _, typ in FIELDS)
    select = ", ".join(f'"{src}" AS {col}' for src, col, _ in FIELDS)
    con.execute(f"""
        INSERT INTO declaration_designations
        SELECT {select} FROM read_json(?, format='newline_delimited',
                                       columns={{{json_cols}}})
    """, [str(jsonl)])

    # GATE D: DB must reproduce the Python counters exactly
    n, nid = con.execute("SELECT COUNT(*), COUNT(DISTINCT id) FROM declaration_designations").fetchone()
    if not (n == nid == scan["records"]):
        raise BuildError(f"GATE D: rows {n} / distinct ids {nid} != scanned {scan['records']}")
    db_by_type = dict(con.execute(
        "SELECT declaration_type, COUNT(*) FROM declaration_designations GROUP BY 1").fetchall())
    if db_by_type != scan["by_type"]:
        raise BuildError(f"GATE D: by-type counts {db_by_type} != {scan['by_type']}")
    for src, col, _ in FIELDS:
        dbnull = con.execute(f"SELECT COUNT(*) FROM declaration_designations WHERE {col} IS NULL").fetchone()[0]
        if dbnull != scan["null_counts"].get(src, 0):
            raise BuildError(f"GATE D: null count {col}: {dbnull} != {scan['null_counts'].get(src, 0)}")
    flags = {
        "ihProgramDeclared": "ih_program_declared", "iaProgramDeclared": "ia_program_declared",
        "paProgramDeclared": "pa_program_declared", "hmProgramDeclared": "hm_program_declared",
        "tribalRequest": "tribal_request"}
    for src, col in flags.items():
        t = con.execute(f"SELECT COUNT(*) FROM declaration_designations WHERE {col}").fetchone()[0]
        if t != scan["flag_true_counts"].get(src, 0):
            raise BuildError(f"GATE D: true-count {col}: {t} != {scan['flag_true_counts'].get(src, 0)}")

    # --- QA: impossible orderings (reported, kept verbatim in the data) ------
    con.execute("""
        CREATE TABLE qa_impossible_orderings AS
        SELECT id, disaster_number, fema_declaration_string, designated_area,
               'incident_end_date < incident_begin_date' AS issue,
               incident_begin_date, incident_end_date
        FROM declaration_designations
        WHERE incident_end_date IS NOT NULL AND incident_end_date < incident_begin_date
        UNION ALL
        SELECT id, disaster_number, fema_declaration_string, designated_area,
               'disaster_closeout_date < declaration_date' AS issue,
               declaration_date, disaster_closeout_date
        FROM declaration_designations
        WHERE disaster_closeout_date IS NOT NULL AND disaster_closeout_date < declaration_date
    """)
    qa_end = con.execute("SELECT COUNT(*) FROM qa_impossible_orderings "
                         "WHERE issue LIKE 'incident_end%'").fetchone()[0]
    if qa_end != scan["incident_end_before_begin_rows"]:
        raise BuildError(f"GATE D: impossible-ordering count {qa_end} != "
                         f"{scan['incident_end_before_begin_rows']}")

    # --- disasters: one row per disaster number, consistency PROVEN ----------
    conflicts: list[tuple[int, str, int, bool]] = []
    for f in DISASTER_LEVEL:
        rows = con.execute(f"""
            SELECT disaster_number, COUNT(DISTINCT {f}) AS n_distinct,
                   BOOL_OR({f} IS NULL) AND BOOL_OR({f} IS NOT NULL) AS mixed_null
            FROM declaration_designations GROUP BY 1
            HAVING COUNT(DISTINCT {f}) > 1
                OR (BOOL_OR({f} IS NULL) AND BOOL_OR({f} IS NOT NULL))
        """).fetchall()
        conflicts += [(dn, f, int(nd), bool(mx)) for dn, nd, mx in rows]
    con.execute("""CREATE TABLE qa_disaster_field_conflicts (
        disaster_number INTEGER, field VARCHAR, n_distinct_values INTEGER,
        mixed_null_and_value BOOLEAN)""")
    if conflicts:
        con.executemany("INSERT INTO qa_disaster_field_conflicts VALUES (?,?,?,?)", conflicts)

    level_cols = ",\n          ".join(f"ANY_VALUE({f}) AS {f}" for f in DISASTER_LEVEL)
    con.execute(f"""
        CREATE TABLE disasters AS
        SELECT disaster_number,
          {level_cols},
          BOOL_OR(ih_program_declared) AS ih_program_declared_any,
          BOOL_OR(ia_program_declared) AS ia_program_declared_any,
          BOOL_OR(pa_program_declared) AS pa_program_declared_any,
          BOOL_OR(hm_program_declared) AS hm_program_declared_any,
          COUNT(*) AS designation_count
        FROM declaration_designations GROUP BY disaster_number
    """)
    # a conflicted (disaster, field) must be NULL, never an arbitrary pick
    for dn, f, _, _ in conflicts:
        con.execute(f"UPDATE disasters SET {f} = NULL WHERE disaster_number = ?", [dn])
    nd = con.execute("SELECT COUNT(*) FROM disasters").fetchone()[0]
    if nd != scan["distinct_disasters"]:
        raise BuildError(f"disasters rows {nd} != distinct disaster numbers {scan['distinct_disasters']}")

    # --- disaster_geographies -------------------------------------------------
    con.execute(f"""
        CREATE TABLE disaster_geographies AS
        SELECT id, disaster_number, state, declaration_type, declaration_date,
               fips_state_code, fips_county_code, place_code, designated_area,
               tribal_request,
               CASE
                 WHEN fips_county_code NOT IN ('000', '999') THEN 'county'
                 WHEN designated_area = 'Statewide' THEN 'statewide'
                 WHEN tribal_request OR regexp_matches(designated_area, '{TRIBAL_PAT}')
                      THEN 'tribal_area'
                 ELSE 'other_non_county'
               END AS geography_type,
               CASE WHEN fips_county_code NOT IN ('000', '999')
                    THEN fips_state_code || fips_county_code END AS county_geoid
        FROM declaration_designations
    """)
    bad_geoid = con.execute("""
        SELECT COUNT(*) FROM disaster_geographies
        WHERE (geography_type = 'county') != (county_geoid IS NOT NULL)
           OR (county_geoid IS NOT NULL AND NOT regexp_matches(county_geoid, '^[0-9]{5}$'))
           OR (county_geoid IS NOT NULL AND (county_geoid[3:] IN ('000', '999')))
    """).fetchone()[0]
    if bad_geoid:
        raise BuildError(f"{bad_geoid} invalid county_geoid rows")
    ng = con.execute("SELECT COUNT(*) FROM disaster_geographies").fetchone()[0]
    if ng != n:
        raise BuildError("disaster_geographies must keep every designation row")

    # --- county summary view: DISTINCT disasters, not designation rows -------
    con.execute("""
        CREATE VIEW disaster_county_summary AS
        SELECT county_geoid, state, fips_state_code, fips_county_code,
               ANY_VALUE(designated_area) AS designated_area_example,
               COUNT(DISTINCT disaster_number) AS distinct_disasters,
               COUNT(*) AS designation_rows,
               MIN(declaration_date) AS first_declaration_date,
               MAX(declaration_date) AS last_declaration_date
        FROM disaster_geographies
        WHERE geography_type = 'county'
        GROUP BY county_geoid, state, fips_state_code, fips_county_code
    """)

    # --- snapshot provenance table -------------------------------------------
    con.execute("""CREATE TABLE snapshot (key VARCHAR, value VARCHAR)""")
    prov = {
        "dataset": "OpenFEMA DisasterDeclarationsSummaries v2",
        "endpoint": ENDPOINT, "full_file_url": FULL_FILE_URL,
        "dataset_page": DATASET_PAGE, "terms_url": TERMS_URL,
        "snapshot_sha256": SNAPSHOT["sha256"],
        "snapshot_bytes": str(SNAPSHOT["bytes"]),
        "records": str(SNAPSHOT["records"]),
        "extraction_start_utc": SNAPSHOT["extraction_start_utc"],
        "extraction_end_utc": SNAPSHOT["extraction_end_utc"],
        "endpoint_count_before": json.dumps(SNAPSHOT["count_before"]),
        "endpoint_count_after": json.dumps(SNAPSHOT["count_after"]),
        "source_last_dataset_refresh": SNAPSHOT["last_dataset_refresh"],
        "acknowledgment": ("This product uses the Federal Emergency Management "
                           "Agency's OpenFEMA API, but is not endorsed by FEMA. "
                           "The Federal Government or FEMA cannot vouch for the data "
                           "or analyses derived from these data after the data have "
                           "been retrieved from the Agency's website(s)."),
        "caveat": ("A disaster declaration is an administrative designation, not a "
                   "hazard catalog or a loss estimate."),
    }
    con.executemany("INSERT INTO snapshot VALUES (?, ?)", list(prov.items()))

    return con


DESCRIPTIONS = {
    "declaration_designations": ("Canonical table: every OpenFEMA DisasterDeclarationsSummaries v2 "
                                 "record (one designated area within one declared disaster), all 29 "
                                 "source fields preserved; PK = source `id`"),
    "disasters": ("One row per disaster_number; declaration-level fields proven consistent across "
                  "that disaster's designation rows (conflicts are NULLed and listed in "
                  "qa_disaster_field_conflicts); program flags are BOOL_OR aggregates"),
    "disaster_geographies": ("Every designation row with a geography_type (county / statewide / "
                             "tribal_area / other_non_county) and a validated 5-digit county_geoid "
                             "where the FIPS components form a real county code"),
    "qa_impossible_orderings": ("QA report: designation rows whose source dates are impossibly "
                                "ordered; kept verbatim in declaration_designations"),
    "qa_disaster_field_conflicts": ("QA report: (disaster_number, field) pairs not constant within "
                                    "the disaster number; the disasters table holds NULL for these"),
    "snapshot": "Provenance of this snapshot (extraction window, counts, hashes, source refresh)",
}


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--jsonl", type=Path)
    ap.add_argument("--paginated", type=Path, help="paginated_select_pull.json for GATE C")
    ap.add_argument("--out", type=Path, default=Path("data/fema_disasters.duckdb"))
    ap.add_argument("--validation-out", type=Path, default=Path("evidence/validation.json"))
    ap.add_argument("--download", action="store_true")
    ap.add_argument("--workdir", type=Path)
    a = ap.parse_args(argv)

    if a.download:
        download_snapshot(a.workdir or Path("source"))
        return 0

    jsonl = a.jsonl
    # GATE A
    size = jsonl.stat().st_size
    digest = sha256_file(jsonl)
    if size != SNAPSHOT["bytes"] or digest != SNAPSHOT["sha256"]:
        raise BuildError(f"GATE A: snapshot identity mismatch (bytes {size}, sha256 {digest}); "
                         f"pin a new snapshot before building")
    print(f"GATE A ok: {size} bytes, sha256 {digest[:16]}...")

    scan = scan_jsonl(jsonl)  # GATE B inside
    print(f"GATE B ok: {scan['records']} records, {scan['distinct_ids']} distinct ids")

    # GATE C
    if not (scan["records"] == scan["distinct_ids"] == SNAPSHOT["records"]
            == SNAPSHOT["count_before"]["count"] == SNAPSHOT["count_after"]["count"]):
        raise BuildError("GATE C: record count does not reconcile with the endpoint counts")
    recon = None
    if a.paginated:
        recon, pids, _ = reconcile_paginated(scan, a.paginated)
        jids = {json.loads(line)["id"] for line in open(jsonl) if line.strip()}
        recon["id_sets_equal"] = (pids == jids)
        if not (recon["row_count_equal"] and recon["id_sets_equal"]
                and recon["strata_by_state_equal"] and recon["strata_by_type_equal"]):
            raise BuildError(f"GATE C: paginated reconciliation failed: {recon}")
        print("GATE C ok: endpoint counts + independent paginated pull reconcile "
              "(no pagination gaps; strata match)")

    a.out.parent.mkdir(parents=True, exist_ok=True)
    con = build_db(jsonl, a.out, scan)
    print("GATE D ok: database reproduces the scan counters")

    sys.path.insert(0, "/home/inason/datapond-maintenance/datapond-build/src")
    from datapond_build.metadata import ensure_metadata
    ensure_metadata(con, descriptions=DESCRIPTIONS, source_url=DATASET_PAGE,
                    license="US government work (OpenFEMA; public domain, with OpenFEMA "
                            "terms & acknowledgment)")

    qa_counts = {t: con.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0]
                 for t in ("qa_impossible_orderings", "qa_disaster_field_conflicts")}
    geo = dict(con.execute(
        "SELECT geography_type, COUNT(*) FROM disaster_geographies GROUP BY 1").fetchall())
    other = [r[0] for r in con.execute(
        "SELECT DISTINCT designated_area FROM disaster_geographies "
        "WHERE geography_type='other_non_county' ORDER BY 1 LIMIT 50").fetchall()]
    demo = con.execute("""
        SELECT COUNT(*) FROM disaster_county_summary WHERE designation_rows > distinct_disasters
    """).fetchone()[0]
    validation = {
        "snapshot": SNAPSHOT, "scan": scan, "paginated_reconciliation": recon,
        "qa_counts": qa_counts, "geography_type_counts": geo,
        "other_non_county_examples": other,
        "counties_where_designation_rows_exceed_distinct_disasters": demo,
        "built_at_utc": dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
    }
    a.validation_out.parent.mkdir(parents=True, exist_ok=True)
    a.validation_out.write_text(json.dumps(validation, indent=2, sort_keys=True) + "\n")
    con.close()
    print(f"built {a.out}; validation -> {a.validation_out}")
    print(json.dumps({"qa": qa_counts, "geography": geo}, indent=1))
    return 0


if __name__ == "__main__":
    sys.exit(main())
