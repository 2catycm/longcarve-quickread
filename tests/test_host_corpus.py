"""Smoke the plugin against a *host* corpus, not a fixture.

Fixtures encode what the author already believes a document looks like, so they
only ever confirm the belief. This file points the ladder at real papers
(section sources of a LaTeX project) and asserts only the invariants that must
hold for any input: traceability, monotone coverage, extractiveness. It skips
loudly when no corpus is on the machine, because a silent pass is the failure
mode this test exists to prevent.
"""
from __future__ import annotations

import os
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import quickread as q  # noqa: E402

DEFAULT_HOST = Path.home() / "repos" / "longcarve-report" / "variants" / "primary" / "report"


def host_sections() -> list[Path]:
    root = Path(os.environ.get("QUICKREAD_HOST", DEFAULT_HOST))
    if not root.exists():
        return []
    found = sorted(root.glob("sections/*.tex")) + sorted(root.glob("sections/*.md"))
    return [p for p in found if p.stat().st_size > 200]


SECTIONS = host_sections()


if not SECTIONS:
    pytest.skip(f"no host corpus at {Path(os.environ.get('QUICKREAD_HOST', DEFAULT_HOST))}",
                allow_module_level=True)


@pytest.mark.parametrize("path", SECTIONS, ids=lambda p: p.name)
def test_invariants_hold_on_host_corpus(path: Path):
    text = path.read_text(encoding="utf-8")
    result = q.build(text)
    assert q.invariants(result, text) == []


@pytest.mark.parametrize("path", SECTIONS, ids=lambda p: p.name)
def test_rungs_shrink_monotonically(path: Path):
    # The one property a "compression ladder" must have on any input. It caught
    # the L4-from-L1 bug that made the abstract longer than the section spines.
    stats = q.build(path.read_text(encoding="utf-8"))["stats"]
    chars = [s["chars"] for level, s in sorted(stats.items(), key=lambda kv: int(kv[0]))
             if int(level) >= 1]
    assert chars == sorted(chars, reverse=True), f"non-monotone: {chars}"


@pytest.mark.parametrize("path", SECTIONS, ids=lambda p: p.name)
def test_extractive_by_default(path: Path):
    # No node may claim default status and still invent text: every leaf sentence
    # must be a byte-for-byte slice of the source.
    text = path.read_text(encoding="utf-8")
    result = q.build(text)
    for node in result["levels"][1]:
        for a, b in node["src"]:
            assert text[a:b].strip() == node["text"].strip()
