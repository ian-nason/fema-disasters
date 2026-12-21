#!/usr/bin/env python3
"""Publish data/fema_disasters.duckdb to Nason/fema-disasters-database.

Uses datapond-build 0.1.5 ``publish_release`` (exact-identity release: data +
dictionary + manifest in one commit, card pinned to that revision, every file
hash-verified at the final revision). The only local addition: the rendered
card gets ``viewer: false`` in its YAML front matter — the HF dataset viewer
cannot preview a DuckDB file and would render noise — so the published card is
dataset documentation only.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

sys.path.insert(0, "/home/inason/datapond-maintenance/datapond-build/src")
import datapond_build.publish as pub  # noqa: E402

_render = pub.render_card


def render_card_viewer_false(*args, **kwargs):
    card = _render(*args, **kwargs)
    assert card.startswith("---\n")
    return card.replace("---\n", "---\nviewer: false\n", 1)


pub.render_card = render_card_viewer_false


def main() -> int:
    here = Path(__file__).resolve().parent
    spec = pub.load_card_spec(here / "card.yaml")
    source_manifest = json.loads((here / "evidence" / "source-manifest.json").read_text())
    result = pub.publish_release(
        here / "data" / "fema_disasters.duckdb", spec,
        dictionary_path=here / "DICTIONARY.md",
        dataset_id="fema-disasters",
        sources=source_manifest,
        coverage=source_manifest["coverage"],
        build={"command": "python publish_to_hf.py (build: python build_database.py "
                          "--jsonl <snapshot>.jsonl --paginated <paginated>.json "
                          "--out data/fema_disasters.duckdb)"},
        changelog_path=here / "CHANGELOG.md",
        manifest_out=here / "evidence" / "release-manifest.json",
    )
    print(f"verified revision: {result.revision}")
    print(f"data revision:     {result.data_revision}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
