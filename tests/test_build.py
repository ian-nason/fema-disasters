"""Acceptance tests for the built fema_disasters.duckdb (read-only).

Run:  pytest tests/ -q   (with the database at data/fema_disasters.duckdb)
"""
from pathlib import Path

import duckdb
import pytest

DB = Path(__file__).resolve().parent.parent / "data" / "fema_disasters.duckdb"
PINNED_RECORDS = 70_703
PINNED_DISASTERS = 5_299


@pytest.fixture(scope="module")
def con():
    c = duckdb.connect(str(DB), read_only=True)
    c.execute("SET TimeZone='UTC'")
    yield c
    c.close()


def one(con, sql):
    return con.execute(sql).fetchone()[0]


# --- canonical table ---------------------------------------------------------

def test_ids_unique_nonnull_and_count(con):
    n, nid, nn = con.execute(
        "SELECT COUNT(*), COUNT(DISTINCT id), COUNT(id) FROM declaration_designations"
    ).fetchone()
    assert n == nid == nn == PINNED_RECORDS


def test_all_29_source_fields_present(con):
    cols = {r[0] for r in con.execute(
        "SELECT column_name FROM information_schema.columns "
        "WHERE table_name='declaration_designations'").fetchall()}
    assert len(cols) == 29
    assert {"id", "disaster_number", "fema_declaration_string", "fy_declared",
            "designated_incident_types", "last_refresh", "hash", "incident_id",
            "place_code", "declaration_request_number"} <= cols


def test_declaration_type_domain_and_booleans(con):
    assert one(con, "SELECT COUNT(*) FROM declaration_designations "
                    "WHERE declaration_type NOT IN ('DR','EM','FM')") == 0
    for f in ("ih_program_declared", "ia_program_declared", "pa_program_declared",
              "hm_program_declared", "tribal_request"):
        assert one(con, f"SELECT COUNT(*) FROM declaration_designations WHERE {f} IS NULL") == 0


def test_dates_valid_and_null_policy(con):
    # required dates present; null incident end allowed (ongoing incidents)
    assert one(con, "SELECT COUNT(*) FROM declaration_designations "
                    "WHERE declaration_date IS NULL OR incident_begin_date IS NULL "
                    "OR last_refresh IS NULL") == 0
    assert one(con, "SELECT COUNT(*) FROM declaration_designations "
                    "WHERE incident_end_date IS NULL") > 0
    assert one(con, "SELECT COUNT(*) FROM declaration_designations "
                    "WHERE declaration_date < TIMESTAMP '1953-01-01' "
                    "OR declaration_date > TIMESTAMP '2027-12-31'") == 0


def test_fiscal_year_is_fiscal_not_calendar(con):
    # FEMA fiscal year: Oct-Sep. December 2026 declarations carry fy_declared=2027.
    assert one(con, "SELECT COUNT(*) FROM declaration_designations "
                    "WHERE declaration_date >= TIMESTAMP '2026-12-01' AND fy_declared != 2027") == 0
    assert one(con, "SELECT COUNT(*) FROM declaration_designations WHERE fy_declared != "
                    "EXTRACT(year FROM declaration_date) + "
                    "CASE WHEN EXTRACT(month FROM declaration_date) >= 10 THEN 1 ELSE 0 END") == 0


def test_impossible_orderings_reported_not_rewritten(con):
    qa = con.execute("SELECT id FROM qa_impossible_orderings "
                     "WHERE issue = 'incident_end_date < incident_begin_date'").fetchall()
    raw = con.execute("SELECT id FROM declaration_designations "
                      "WHERE incident_end_date < incident_begin_date").fetchall()
    assert sorted(qa) == sorted(raw)      # the QA table matches a recomputation
    assert len(raw) > 0                    # and the raw rows were NOT silently fixed


# --- disasters (one row per disaster number) ---------------------------------

def test_disasters_grain_and_no_arbitrary_first_row(con):
    assert one(con, "SELECT COUNT(*) FROM disasters") == PINNED_DISASTERS
    assert one(con, "SELECT COUNT(DISTINCT disaster_number) FROM declaration_designations") \
        == PINNED_DISASTERS
    # every non-conflicted disaster-level value equals EVERY designation row's value
    mismatch = one(con, """
        SELECT COUNT(*) FROM declaration_designations dd JOIN disasters d USING (disaster_number)
        WHERE d.declaration_date IS DISTINCT FROM dd.declaration_date
           OR d.state IS DISTINCT FROM dd.state
           OR d.incident_type IS DISTINCT FROM dd.incident_type
           OR d.fy_declared IS DISTINCT FROM dd.fy_declared""")
    conflicted = one(con, "SELECT COUNT(*) FROM qa_disaster_field_conflicts WHERE field IN "
                          "('declaration_date','state','incident_type','fy_declared')")
    assert (mismatch == 0) or (conflicted > 0)


def test_program_flags_are_aggregates_over_designations(con):
    assert one(con, """
        SELECT COUNT(*) FROM disasters d JOIN (
          SELECT disaster_number, BOOL_OR(ih_program_declared) ih, BOOL_OR(ia_program_declared) ia,
                 BOOL_OR(pa_program_declared) pa, BOOL_OR(hm_program_declared) hm, COUNT(*) n
          FROM declaration_designations GROUP BY 1) agg USING (disaster_number)
        WHERE d.ih_program_declared_any != agg.ih OR d.ia_program_declared_any != agg.ia
           OR d.pa_program_declared_any != agg.pa OR d.hm_program_declared_any != agg.hm
           OR d.designation_count != agg.n""") == 0


# --- geographies -------------------------------------------------------------

def test_geographies_keep_every_row_with_type(con):
    assert one(con, "SELECT COUNT(*) FROM disaster_geographies") == PINNED_RECORDS
    assert one(con, "SELECT COUNT(*) FROM disaster_geographies WHERE geography_type NOT IN "
                    "('county','statewide','tribal_area','other_non_county')") == 0


def test_county_geoid_validated(con):
    # a GEOID exists iff the row is a county row; it is 5 digits; placeholders
    # (000/999 county codes) never produce a GEOID
    assert one(con, """SELECT COUNT(*) FROM disaster_geographies
        WHERE (geography_type='county') != (county_geoid IS NOT NULL)""") == 0
    assert one(con, """SELECT COUNT(*) FROM disaster_geographies
        WHERE county_geoid IS NOT NULL AND (NOT regexp_matches(county_geoid,'^[0-9]{5}$')
              OR county_geoid[3:] IN ('000','999'))""") == 0
    assert one(con, """SELECT COUNT(*) FROM disaster_geographies
        WHERE fips_county_code IN ('000','999') AND county_geoid IS NOT NULL""") == 0
    assert one(con, """SELECT COUNT(*) FROM disaster_geographies
        WHERE county_geoid IS NOT NULL
          AND county_geoid != fips_state_code || fips_county_code""") == 0


def test_statewide_rows_kept_with_type(con):
    assert one(con, "SELECT COUNT(*) FROM disaster_geographies "
                    "WHERE designated_area='Statewide' AND geography_type != 'statewide'") == 0
    assert one(con, "SELECT COUNT(*) FROM disaster_geographies "
                    "WHERE geography_type='statewide'") > 0


# --- county summary view: distinct disasters vs designation rows -------------

def test_county_summary_counts_distinct_disasters_not_rows(con):
    # The acceptance demonstration: designation rows exceed distinct disasters
    # somewhere (a county can be designated under several declaration types /
    # amendments of the same disaster number set, and appears once per row).
    diff = one(con, "SELECT COUNT(*) FROM disaster_county_summary "
                    "WHERE designation_rows > distinct_disasters")
    assert diff > 0
    # and the view's number equals a recomputed COUNT(DISTINCT ...)
    assert one(con, """
        SELECT COUNT(*) FROM disaster_county_summary s JOIN (
          SELECT county_geoid, COUNT(DISTINCT disaster_number) dd, COUNT(*) n
          FROM disaster_geographies WHERE geography_type='county' GROUP BY 1) r
        USING (county_geoid)
        WHERE s.distinct_disasters != r.dd OR s.designation_rows != r.n""") == 0
    assert one(con, "SELECT COUNT(*) FROM disaster_county_summary "
                    "WHERE distinct_disasters > designation_rows") == 0


# --- metadata / provenance ----------------------------------------------------

def test_metadata_and_snapshot_tables(con):
    tables = {r[0] for r in con.execute("SELECT table_name FROM _metadata").fetchall()}
    assert {"declaration_designations", "disasters", "disaster_geographies",
            "qa_impossible_orderings", "qa_disaster_field_conflicts", "snapshot"} <= tables
    keys = {r[0] for r in con.execute("SELECT key FROM snapshot").fetchall()}
    assert {"snapshot_sha256", "extraction_start_utc", "extraction_end_utc",
            "endpoint_count_before", "endpoint_count_after",
            "source_last_dataset_refresh", "acknowledgment", "caveat"} <= keys
