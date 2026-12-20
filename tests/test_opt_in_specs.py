"""The opt-in spec `BRATECA_with_text`: what `scripts/write_opt_in_specs.py` writes, and its end-to-end run.

It is a copy of `event_configs.yaml` with the free text the default spec leaves out: the items' notes and
typed administration times, the pharmacists' intervention notes, and the clinical notes, which the
`brateca_pre_meds` pre-stage stages with `with_text: true`.
"""

import doctest
import importlib.util
import sys
from importlib.metadata import entry_points
from pathlib import Path

import polars as pl
import pytest
import yaml
from conftest import BROKEN_TIME_ITEM, COMMA_TIME_ITEM, NOTE_ROWS, SUBJECTS
from MEDS_extract.config import MessyConfig
from sumeds.testing import read_codes, run_cli

from BRATECA_MEDS.pre_MEDS import STAGE_NAME

ROOT = Path(__file__).parents[1]
PACKAGE_DIR = ROOT / "src" / "BRATECA_MEDS"
NAME = "BRATECA_with_text"


def _writer():
    fp = ROOT / "scripts" / "write_opt_in_specs.py"
    spec = importlib.util.spec_from_file_location("write_opt_in_specs", fp)
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


def _raw(name: str) -> dict:
    return yaml.safe_load((PACKAGE_DIR / name).read_text())


def test_the_writer_examples():
    result = doctest.testmod(_writer(), optionflags=doctest.NORMALIZE_WHITESPACE)
    assert result.attempted > 0 and result.failed == 0


def test_the_written_spec_is_up_to_date():
    """Run `uv run python scripts/write_opt_in_specs.py` after changing event_configs.yaml."""
    writer = _writer()
    fp = writer.WITH_TEXT_SPEC
    assert fp.read_text() == writer.render(writer.BASE_SPEC.read_text(), writer.own_blocks(fp.read_text()))


def test_exactly_these_specs_are_registered():
    registered = {e.name: e.value for e in entry_points(group="MEDS_extract.pipelines")}
    assert registered == {
        "BRATECA": "BRATECA_MEDS:event_configs.yaml",
        NAME: "BRATECA_MEDS:event_configs_with_text.yaml",
    }
    assert MessyConfig.load(NAME).dataset_name == NAME


def test_the_opt_in_spec_is_the_default_spec_plus_the_free_text():
    default, with_text = _raw("event_configs.yaml"), _raw("event_configs_with_text.yaml")
    assert with_text.pop("B1_ClinicalNote")
    for event in ("item_note", "item_schedule", "pharmacist_intervention_note"):
        assert with_text["B1_PrescriptionItem"].pop(event)
    assert default["etl"].pop("pre_stages") == [STAGE_NAME]
    assert with_text["etl"].pop("pre_stages") == [{STAGE_NAME: {"with_text": True}}]
    assert default["etl"].pop("dataset_name") == "BRATECA"
    assert with_text["etl"].pop("dataset_name") == NAME
    assert with_text == default


@pytest.fixture(scope="module")
def text_output(tmp_path_factory, raw_dir: Path) -> Path:
    output_dir = tmp_path_factory.mktemp("with_text") / "MEDS_cohort"
    run_cli(
        "meds-extract-run",
        f"spec={NAME}",
        f"output_dir={output_dir}",
        "do_download=false",
        f"input_dir={raw_dir}",
        "skip_stages=[sumeds_enrich]",
    )
    return output_dir


@pytest.fixture(scope="module")
def text_data(text_output: Path) -> pl.DataFrame:
    return pl.concat(
        [pl.read_parquet(fp) for fp in (text_output / "data").rglob("*.parquet")], how="diagonal_relaxed"
    )


def _text(data: pl.DataFrame, code: str) -> list[str]:
    return data.filter(pl.col("code") == code).sort("time")["text_value"].to_list()


def test_clinical_notes(text_data: pl.DataFrame):
    notes = text_data.filter(pl.col("code").str.starts_with("CLINICAL_NOTE//")).sort("time")
    assert notes.select("subject_id", "admission_id", "code").rows() == [
        (SUBJECTS[1], 1, "CLINICAL_NOTE//UNK"),
        (SUBJECTS[1], 1, "CLINICAL_NOTE//Enfermeiro"),
    ]
    assert notes["text_value"].to_list() == [row[4] for row in NOTE_ROWS]


def test_item_and_intervention_text(text_data: pl.DataFrame):
    assert _text(text_data, "MEDICATION_NOTE//Dipirona 500 mg/mL") == ["Diluir: SF\r\r\nCorrer em 30 min"]
    assert _text(text_data, "PHARMACIST_INTERVENTION_NOTE//Dose acima da usual") == ["Sugerido ajuste"]
    # The administration times the pre-stage repaired, as typed.
    assert _text(text_data, f"MEDICATION_SCHEDULE//{COMMA_TIME_ITEM[4]}") == ["08,14,20"]
    assert _text(text_data, f"MEDICATION_SCHEDULE//{BROKEN_TIME_ITEM[4]}") == ["08\n\n20"]


def test_the_default_events_are_unchanged(text_data: pl.DataFrame, data: pl.DataFrame):
    """Every event of the default spec is in the opt-in output, and nothing else but the free text."""
    key = ["subject_id", "time", "code"]
    extra = text_data.join(data, on=key, how="anti", nulls_equal=True)
    assert data.join(text_data, on=key, how="anti", nulls_equal=True).is_empty()
    assert set(extra["code"].str.extract(r"^([A-Z_]+)//", 1)) == {
        "CLINICAL_NOTE",
        "MEDICATION_NOTE",
        "MEDICATION_SCHEDULE",
        "SOLUTION_SCHEDULE",
        "PROCEDURE_SCHEDULE",
        "DIET_SCHEDULE",
        "PHARMACIST_INTERVENTION_NOTE",
    }


def test_every_text_code_is_described(text_output: Path):
    rows = read_codes(text_output)
    assert all(row.get("description") for row in rows.values())
    assert rows["CLINICAL_NOTE//Enfermeiro"]["description"] == (
        "Clinical note by Enfermeiro (B1_ClinicalNote.Note_Text, Notetaker_Position); text: the note"
    )
