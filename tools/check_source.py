#!/usr/bin/env python3
"""check-source: has the OpenFEMA DisasterDeclarationsSummaries v2 source moved?

Bounded check (two small GET requests, no data download):
  1. the live endpoint's $inlinecount record count;
  2. the live endpoint's maximum row-level lastRefresh ($orderby=lastRefresh desc).

Compares both against the identity pinned at the last release and prints one of:
  unchanged        both identities match the pinned release
  changed-payload  record count and/or lastDataSetRefresh moved (a new snapshot
                   exists at the source; rebuild to pick it up)
  inaccessible     a check could not be performed

Intended cadence: DAILY (the source itself refreshes about daily, shortly after
03:00 UTC). No scheduler is installed with this repository; run it manually or
from whatever scheduler you already operate, e.g.:
    python tools/check_source.py          # exit 0 unchanged, 1 changed, 2 inaccessible

NOTE 1: the catalog's `lastDataSetRefresh` (v1 DataSets entry openfema-47) ticks
every few minutes regardless of content change, so it is deliberately NOT used
as the change signal; record count + max row lastRefresh are.
NOTE 2: the OpenFEMA documentation pages (fema.gov/about/openfema/...) sometimes
return HTTP 403 to non-browser clients while the data API itself serves normally;
that is a docs-page restriction, not a data-source failure, and this check only
touches the data API.
"""
from __future__ import annotations

import json
import sys
import urllib.request

ENDPOINT = "https://www.fema.gov/api/open/v2/DisasterDeclarationsSummaries"

# identity pinned at the last published release (snapshot of 2026-12-21)
PINNED = {
    "record_count": 70_702,
    "max_row_last_refresh": "2026-12-19T12:05:26.678Z",
}


def get_json(url: str) -> dict:
    with urllib.request.urlopen(urllib.request.Request(url), timeout=60) as r:
        return json.load(r)


def main() -> int:
    try:
        live = get_json(ENDPOINT + "?%24inlinecount=allpages&%24top=1&%24select=id")
        count = live["metadata"]["count"]
        newest = get_json(ENDPOINT + "?%24orderby=lastRefresh%20desc&%24top=1"
                          "&%24select=lastRefresh&%24metadata=off")
        max_refresh = newest["DisasterDeclarationsSummaries"][0]["lastRefresh"]
    except Exception as e:  # noqa: BLE001 - report, don't crash
        print(f"inaccessible: {e}")
        return 2
    remote = {"record_count": count, "max_row_last_refresh": max_refresh}
    print(f"pinned : {PINNED}")
    print(f"remote : {remote}")
    if remote == PINNED:
        print("unchanged")
        return 0
    print("changed-payload: the source has refreshed since the pinned release; "
          "a rebuild replaces the whole snapshot (never appends).")
    return 1


if __name__ == "__main__":
    sys.exit(main())
