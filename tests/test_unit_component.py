"""BRATECA codes that end in a unit, tested with suMEDS's shared `UnitComponentContract`.

The contract finds every code of the spec whose last component is a unit and evaluates it with dftly, as
MEDS-Extract does: the component is the unit stripped, `UNK` where a row records none or a blank one,
and the `unit` metadata stays the raw column. `expected_unit_events` pins the events it finds, so a new
code that ends in a unit is a conscious change here. `require_unit_in_code` checks the other direction:
every event whose `_metadata._self.unit` reads a row column gives that unit in its code (WEIGHT and
HEIGHT state a fixed unit, which no row column holds).
"""

from pathlib import Path

import polars as pl
import yaml
from dftly import Parser
from sumeds.testing.contracts import UnitComponentContract

CONFIG_FP = Path(__file__).parents[1] / "src" / "BRATECA_MEDS" / "event_configs.yaml"


class TestUnitComponents(UnitComponentContract):
    spec = "BRATECA"
    expected_unit_events = ("B1_Exam/lab",)
    require_unit_in_code = True


def test_lab_description_brackets_the_stripped_unit():
    """The description brackets the stripped unit, which suMEDS removes to describe the stem; without a unit
    it is the stem's description already."""
    block = yaml.safe_load(CONFIG_FP.read_text())["B1_Exam"]
    units = [" mg/dL", "  ", None]
    raw = pl.DataFrame(
        {"Unit": units, "Exam_Name": [" Ureia", "Ureia ", "Ureia"]}, schema_overrides={"Unit": pl.String}
    )
    unit = {name: block["_table"]["cols"][name] for name in ("_exam", "_unit")}
    description = {"description": block["lab"]["_metadata"]["_self"]["description"]}
    out = raw.with_columns(**Parser.to_polars(unit)).select(**Parser.to_polars(description))
    assert out["description"].to_list() == [
        "Laboratory result: Ureia [mg/dL] (B1_Exam.Exam_Name, Unit)",
        "Laboratory result: Ureia (B1_Exam.Exam_Name, Unit)",
        "Laboratory result: Ureia (B1_Exam.Exam_Name, Unit)",
    ]
