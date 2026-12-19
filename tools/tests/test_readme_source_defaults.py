"""The README's source-check lists and defaults match the spec every port is held to.

Each port asserts its constants equal ``conformance/primitives.json``, so checking
the README against that file catches a drift in any port as well as in the prose.
Only the README is pinned: the CHANGELOG records what was true when each entry
was written, and pinning it would rewrite history.
"""

from __future__ import annotations

import json
import re
from pathlib import Path

import pytest

from vicary.eval import conformance


@pytest.fixture(scope="module")
def spec() -> dict:
    directory = conformance.conformance_dir()
    assert directory is not None, "no conformance/ directory found — the spec is missing"
    return json.loads((directory / "primitives.json").read_text("utf-8"))["source_allowlist"]


@pytest.fixture(scope="module")
def readme() -> str:
    directory = conformance.conformance_dir()
    assert directory is not None
    return (Path(directory).parent / "README.md").read_text("utf-8")


def _association_rows(readme: str) -> list[list[str]]:
    """The cells of the association-type table, header and rule rows dropped."""
    header = "| type | cue | masks a listed name when | example masked |"
    assert header in readme, "the README's association-type table header moved or changed"
    rows = []
    for line in readme.split(header, 1)[1].splitlines()[2:]:
        if not line.startswith("|"):
            break
        rows.append([cell.strip() for cell in line.strip("|").split("|")])
    return rows


def test_the_association_table_lists_each_type_and_its_cue_in_order(
    spec: dict, readme: str
) -> None:
    rows = _association_rows(readme)
    assert [row[0].strip("`") for row in rows] == spec["association_types"]
    assert [row[1] for row in rows] == [
        spec["association_settings"][name]["cue"] for name in spec["association_types"]
    ]


def test_each_example_word_in_the_association_table_is_in_its_types_terms(
    spec: dict, readme: str
) -> None:
    for row in _association_rows(readme):
        name, when = row[0].strip("`"), row[2]
        examples = [word for word in re.findall(r"\*([^*]+)\*", when) if word not in ("my", "our")]
        assert examples, f"{name}: no italic example words left to check"
        terms = spec["association_settings"][name]["terms"]
        missing = [word for word in examples if word not in terms]
        assert not missing, f"{name}: README examples not in its terms: {missing}"


def test_the_type_count_and_off_by_default_match(spec: dict, readme: str) -> None:
    count = {6: "six"}.get(len(spec["association_types"]))
    assert count and f"There are {count} association types, all **off by default**" in readme
    assert spec["default_associations"] == []


def test_the_default_rule_is_the_one_marked_default(spec: dict, readme: str) -> None:
    marked = re.findall(r'`"(\w+)"` \(default\)', readme)
    assert marked == [spec["default_rule"]]
    assert f'`"{spec["default_rule"]}"` (default), `"every"`' in readme
    assert spec["rules"] == [spec["default_rule"], "every"]


def test_the_abbreviations_that_never_end_a_sentence_match(spec: dict, readme: str) -> None:
    found = re.search(r"not at the period of\s+(.+?)\s+or\s+(\S+),", readme, re.S)
    assert found, "the README's abbreviation sentence moved or changed"
    listed = [word.strip() for word in found.group(1).split(",")] + [found.group(2)]
    assert [word.lower() for word in listed] == spec["abbreviations"]


def test_the_proximity_default_and_range_match(spec: dict, readme: str) -> None:
    assert (
        f'`"{spec["proximity_sentence"]}"`, or a number of words from 1 to {spec["max_proximity"]}'
        in readme
    )
    assert re.search(rf'\| `proximity` \|.*\| `"{spec["proximity_sentence"]}"` \|', readme)


def test_the_writer_action_examples_are_in_the_shared_cues(spec: dict, readme: str) -> None:
    row = next(line for line in readme.splitlines() if line.startswith("| `interaction` →"))
    writer, on_writer = re.findall(r'"([^"]+)"', row)[:2]
    assert re.findall(r"\*(\w+)\*", writer)[0] in spec["interaction"]["writer_actions"]
    assert re.findall(r"\*(\w+)\*", on_writer)[0] in spec["interaction"]["actions_on_writer"]
    assert "`WRITER_ACTIONS`, `ACTIONS_ON_WRITER`" in row
