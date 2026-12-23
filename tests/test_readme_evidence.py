"""The evidence numbers in the README's summary and limits are recomputed here."""

from __future__ import annotations

import csv
import re
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
INVESTIGATIONS = ROOT / "docs" / "investigations"
PAGES = ("README.md", "docs/STATE_OF_OPENPHASE.md")
#: Source prefix in independent_vle_check.csv -> the system as the pages name it.
SYSTEMS = {
    "han2012": "methane + ethane down to 126 K",
    "seong2008": "propane + n-butane",
    "lim2004": "propane + isobutane",
}


def _flat(relative: str) -> str:
    return " ".join((ROOT / relative).read_text(encoding="utf-8").split())


def _rows(name: str) -> list[dict[str, str]]:
    with (INVESTIGATIONS / name).open(encoding="utf-8", newline="") as stream:
        return list(csv.DictReader(stream))


def test_the_gas_measurements_and_their_papers() -> None:
    rows = _rows("gas_vle_points.csv") + _rows("gas_vle_library_points.csv")
    papers = {row["source_id"] for row in rows}
    readme = _flat("README.md")
    assert (
        f"Compared with {len(rows)} measured bubble pressures of gas mixtures from "
        f"{len(papers)} published papers"
    ) in readme, (len(rows), len(papers))


@pytest.mark.parametrize("page", PAGES)
def test_the_other_laboratories(page: str) -> None:
    mixtures = {
        row["point_id"]
        for row in _rows("independent_vle_points.csv")
        if row["pure_end"] == "False"
    }
    text = _flat(page).replace("(methane", "methane")
    for prefix, name in SYSTEMS.items():
        errors = [
            abs(float(row["percent_error"]))
            for row in _rows("independent_vle_check.csv")
            if row["model"] == "zero"
            and row["point_id"] in mixtures
            and row["point_id"].startswith(prefix)
        ]
        assert errors, prefix
        quoted = f"{name}, {sum(errors) / len(errors):.2f} %"
        assert quoted in text, quoted


def test_the_pictures_exist_and_have_descriptions() -> None:
    pictures = re.findall(
        r"!\[([^\]]+)\]\(([^)]+)\)", (ROOT / "README.md").read_text(encoding="utf-8")
    )
    assert len(pictures) == 3
    for description, path in pictures:
        assert len(description) > 20
        assert (ROOT / path).read_bytes().startswith(b"\x89PNG")
