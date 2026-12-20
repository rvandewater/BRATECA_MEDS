"""End-to-end run of the packaged ETL over a tiny, fully synthetic input.

This writes a few made-up rows in the release's layout and CSV dialect (tests/conftest.py), malformed
records included, and runs `meds-extract-run spec=BRATECA` over them with downloading disabled. Driving
it through the registered name rather than a path makes this test cover the entry-point registrations
(the spec and the `brateca_pre_meds` pre-stage) too. It leaves out the spec's suMEDS enrichment stage
(`skip_stages=[sumeds_enrich]`); `test_run_with_enrichment.py` runs it over the same input, offline. It
checks the spec's mechanics (column references, parsing, units, the repairs, the splits), not that a
real release still matches the spec: only a run over the real files can do that, see "Summary
statistics" in the README.
"""

from datetime import datetime
from pathlib import Path

import polars as pl
import pyarrow.parquet as pq
import pytest
from conftest import (
    COMMA_MOTIVE,
    DEATH_ADMISSIONS,
    H10_ADMISSIONS,
    N_ADMISSIONS,
    N_SUBJECTS,
    PRESCRIPTION_HOSPITALS,
    SUBJECTS,
)
from meds import CodeMetadataSchema, DataSchema
from sumeds.testing import dataset_metadata, read_codes

SPEC = "BRATECA"
RAW_VERSION = "1.0"


def events(data: pl.DataFrame, code: str) -> pl.DataFrame:
    return data.filter(pl.col("code") == code)


def test_layout_and_identity(meds_output: Path):
    data_files = sorted((meds_output / "data").rglob("*.parquet"))
    assert data_files, f"no data shards under {meds_output / 'data'}"
    for fp in data_files:
        DataSchema.validate(pq.read_table(fp))
    dataset = dataset_metadata(meds_output)
    assert dataset["dataset_name"] == SPEC
    assert dataset["dataset_version"].startswith(f"{RAW_VERSION}:")
    assert dataset["site_id_columns"] == ["hospital_id"]
    assert dataset["raw_source_id_columns"] == ["admission_id", "prescription_id"]


def test_subjects_are_patients_within_their_network(data: pl.DataFrame):
    """`10 * Patient_ID + network`: the spec's mapping agrees with `NETWORK` on every network, the admissions
    of one patient share a subject, and one `Patient_ID` at H1 and at H10 is two subjects."""
    assert sorted(data["subject_id"].unique()) == sorted(set(SUBJECTS.values()))
    admissions = events(data, "HOSPITAL_ADMISSION")
    assert admissions.height == N_ADMISSIONS
    assert dict(admissions.select("admission_id", "subject_id").iter_rows()) == SUBJECTS
    assert set(admissions["hospital_id"]) == {"H1", "H8", "H9", "H10"}
    assert SUBJECTS[1] == SUBJECTS[2] != SUBJECTS[12]


def test_every_event_of_an_admission_is_its_patient_s(data: pl.DataFrame):
    """Events carry their admission, prescriptions written at another hospital of the network included; only
    the patient's birth and static demographics carry none."""
    timed = data.filter(pl.col("time").is_not_null() & (pl.col("code") != "MEDS_BIRTH"))
    assert timed["admission_id"].null_count() == 0
    pairs = timed.select("admission_id", "subject_id").unique()
    assert dict(pairs.iter_rows()) == SUBJECTS
    assert pairs.height == N_ADMISSIONS
    for adm, hospital in PRESCRIPTION_HOSPITALS.items():
        prescription = events(data, "PRESCRIPTION").filter(pl.col("admission_id") == adm)
        assert prescription.select("subject_id", "hospital_id").rows() == [(SUBJECTS[adm], hospital)]


def test_a_patient_s_admissions_share_a_split(meds_output: Path):
    splits = pl.read_parquet(meds_output / "metadata" / "subject_splits.parquet")
    assert sorted(splits["subject_id"]) == sorted(set(SUBJECTS.values()))
    assert set(splits["split"]) <= {"train", "tuning", "held_out"}


def test_every_event_block_produces_events(data: pl.DataFrame):
    codes = set(data["code"])
    assert {
        "MEDS_BIRTH",
        "SEX//F",
        "SKIN_COLOR//Sem Informação",
        "HOSPITAL_ADMISSION",
        "WEIGHT",
        "HEIGHT",
        "HOSPITAL_DISCHARGE//ALTA MELHORADO",
        "MEDS_DEATH",
        "LAB//Creatinina//mg/dL",
        "LAB//Creatinina//mg/dl",
        "LAB//Proteina C reativa//UNK",
        "LAB//Gasometria pH//UNK",
        "PRESCRIPTION",
        "WARD//PUBLICLY_FUNDED",
        "WARD//INTENSIVE_CARE",
        "WARD//COVID-19",
        "WARD//EMERGENCY",
        "PHARMACY_ASSESSMENT",
        "MEDICATION//Dipirona 500 mg/mL",
        "SOLUTION//Soro fisiologico 0,9%",
        "PROCEDURE//Hemograma completo",
        "DIET//Dieta branda",
        "DIET//Dieta liquida",
        "MEDICATION_SUSPENSION//Omeprazol 40 mg",
        "ALLERGY//MEDICATION//Cefalexina 500 mg",
        "PHARMACIST_INTERVENTION//Dose acima da usual",
    } <= codes


def test_malformed_records_are_repaired(data: pl.DataFrame):
    """The records the release splits at unquoted commas and line breaks are read whole."""
    assert events(data, f"HOSPITAL_DISCHARGE//{COMMA_MOTIVE}")["admission_id"].to_list() == [3]
    assert events(data, "MEDICATION//Metoclopramida 10 mg")["admission_id"].to_list() == [9]
    assert events(data, "MEDICATION//Ondansetrona 8 mg")["admission_id"].to_list() == [10]


def test_deaths(data: pl.DataFrame):
    """A motive beginning with óbito is a death; one that mentions a fetal death on the mother's discharge is
    not."""
    deaths = events(data, "MEDS_DEATH")
    assert set(deaths["admission_id"]) == DEATH_ADMISSIONS
    assert set(deaths["subject_id"]) == {SUBJECTS[a] for a in DEATH_ADMISSIONS}
    discharge = events(data, "HOSPITAL_DISCHARGE//Óbito")
    assert deaths["time"].to_list() == discharge["time"].to_list()


def test_date_only_discharges_are_placed_at_the_end_of_their_day(data: pl.DataFrame):
    discharges = data.filter(pl.col("code").str.starts_with("HOSPITAL_DISCHARGE//"))
    admissions = events(data, "HOSPITAL_ADMISSION")
    stays = admissions.select("admission_id", start="time").join(
        discharges.select("admission_id", end="time"), on="admission_id"
    )
    assert stays.height == N_ADMISSIONS
    assert (stays["end"] >= stays["start"]).all()
    for adm in H10_ADMISSIONS:
        end = stays.filter(pl.col("admission_id") == adm)["end"].item()
        assert (end.hour, end.minute, end.second) == (23, 59, 59)
    assert stays.filter(pl.col("admission_id") == 1)["end"].item() == datetime(2028, 3, 5, 14, 30)


def test_measurements(data: pl.DataFrame):
    # A weight of 0 is dropped.
    assert events(data, "WEIGHT").select("admission_id", "numeric_value").rows() == [(1, 72.5)]
    assert events(data, "HEIGHT")["numeric_value"].to_list() == [170.0]
    lab = events(data, "LAB//Creatinina//mg/dL")
    assert lab["numeric_value"].to_list() == pytest.approx([1.1])
    assert lab["time"].to_list() == [datetime(2028, 3, 2, 12)]


def test_exam_names_are_stripped(data: pl.DataFrame):
    hb = events(data, "LAB//Hemoglobina//g/dL")
    assert hb["numeric_value"].to_list() == pytest.approx([12.5, 12.9])
    assert not data.filter(pl.col("code").str.contains("// | //"))["code"].to_list()


def test_one_birth_and_static_demographics_per_patient(data: pl.DataFrame):
    """Recorded on each admission, and alike on a patient's admissions: one event per patient."""
    static = data.filter(pl.col("code").str.contains(r"^(SEX|SKIN_COLOR)//"))
    assert static.height == 2 * N_SUBJECTS
    assert static["time"].is_null().all()
    births = events(data, "MEDS_BIRTH")
    assert sorted(births["subject_id"]) == sorted(set(SUBJECTS.values()))


def test_prescription_items(data: pl.DataFrame):
    item = events(data, "MEDICATION//Dipirona 500 mg/mL")
    assert item.select("subject_id", "admission_id", "prescription_id", "route").rows() == [
        (SUBJECTS[1], 1, 1001, "IV")
    ]
    assert item["time"].to_list() == [datetime(2028, 3, 2, 11)]  # the prescription's date
    assert item["numeric_value"].to_list() == [500.0]
    assert item["dose"].to_list() == [1.0]
    assert item["daily_frequency"].to_list() == [4.0]
    # The item without a name is left out.
    assert set(data.filter(pl.col("prescription_id") == 1008)["code"]) <= {"PRESCRIPTION", "WARD//EMERGENCY"}
    intervention = events(data, "PHARMACIST_INTERVENTION//Dose acima da usual")
    assert intervention.select("text_value", "intervention_error", "intervention_cost").rows() == [
        ("a", True, False)
    ]


def test_free_text_is_not_extracted(data: pl.DataFrame):
    text = data["text_value"].drop_nulls().to_list()
    assert text == ["a"]


def test_code_metadata(meds_output: Path):
    CodeMetadataSchema.validate(pq.read_table(meds_output / "metadata" / "codes.parquet"))
    rows = read_codes(meds_output)
    assert all(row.get("description") for row in rows.values()), [
        code for code, row in rows.items() if not row.get("description")
    ]
    assert rows["LAB//Creatinina//mg/dl"]["unit"] == "mg/dL"  # suMEDS writes UCUM
    assert rows["LAB//Creatinina//mg/dl"]["unit_source_value"] == "mg/dl"
    assert rows["WEIGHT"]["unit"] == "kg"
    # `sumeds_link_unit_siblings` gives codes that differ only in their unit a stem as parent, and the
    # stem a row of its own, described without the unit.
    assert rows["LAB//Creatinina//mg/dL"]["parent_codes"] == ["LAB//Creatinina"]
    assert rows["LAB//Creatinina"]["description"] == "Laboratory result: Creatinina (B1_Exam.Exam_Name, Unit)"
    assert rows["LAB//Creatinina"]["unit"] is None
    assert rows["MEDS_DEATH"]["description"].startswith("Death in hospital")
