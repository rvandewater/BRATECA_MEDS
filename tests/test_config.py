"""Offline checks of the packaged MESSY spec.

``MessyConfig.load`` resolves the registered ``MEDS_extract.pipelines`` entry point to the packaged spec
and compiles every event block (``sources:`` interpolations stay unresolved, so no credentials are
needed). This proves the entry point is wired, the YAML ships as package data and the spec parses.
"""

from pathlib import Path

import yaml
from MEDS_extract.config import MessyConfig

SPEC = "BRATECA"
CONFIG_FP = Path(__file__).parents[1] / "src" / "BRATECA_MEDS" / "event_configs.yaml"
NOT_TABLES = {"etl", "sources", "_defaults"}


def test_registered_spec_loads():
    config = MessyConfig.load(SPEC)
    assert config.dataset_name == SPEC
    assert set(config.table_prefixes) == {"B1_Admission", "B1_Exam", "B1_Prescription", "B1_PrescriptionItem"}


def test_spec_names_the_pre_stage_and_splits_subjects_itself():
    """`brateca_pre_meds` runs first; the subjects are patients, which MEDS-Extract's own split keeps
    whole."""
    from BRATECA_MEDS.pre_MEDS import STAGE_NAME

    etl = yaml.safe_load(CONFIG_FP.read_text())["etl"]
    assert etl["pre_stages"] == [STAGE_NAME]
    assert "external_splits_json_fp" not in etl


def test_every_event_describes_its_codes():
    """Every event block carries a `_self` description, so every code family is described."""
    raw = yaml.safe_load(CONFIG_FP.read_text())
    events = {
        f"{table}/{name}": block
        for table, blocks in raw.items()
        if table not in NOT_TABLES
        for name, block in blocks.items()
        if not name.startswith("_")
    }
    undescribed = [
        name
        for name, block in events.items()
        if not block.get("_metadata", {}).get("_self", {}).get("description")
    ]
    assert not undescribed, f"event blocks without a description: {undescribed}"
