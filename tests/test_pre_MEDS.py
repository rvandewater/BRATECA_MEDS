"""The `brateca_pre_meds` pre-stage over the synthetic release: repaired tables and checked ids."""

import csv
import shutil
from pathlib import Path

import polars as pl
import pytest
from conftest import ADMISSIONS, COMMA_MOTIVE, HEADERS, SUBJECTS

from BRATECA_MEDS.pre_MEDS import prepare
from BRATECA_MEDS.repair_csv import MalformedRecordError, repair_table


@pytest.fixture(scope="module")
def staged(tmp_path_factory, raw_dir: Path) -> Path:
    out = tmp_path_factory.mktemp("pre_meds")
    prepare(raw_dir, out)
    return out


def copy_with_hospital(raw_dir: Path, dest: Path, old: str, new: str, tables: str = "*") -> Path:
    """The synthetic release with hospital `old` relabelled `new` in the tables matching `tables`."""
    shutil.copytree(raw_dir, dest)
    for fp in dest.glob(f"{tables}.csv"):
        fp.write_text(fp.read_text(encoding="utf-8").replace(f"{old},", f"{new},"), encoding="utf-8")
    return dest


def read(fp: Path) -> list[list[str]]:
    with fp.open(newline="", encoding="utf-8") as fh:
        return list(csv.reader(fh))


def test_only_malformed_tables_are_rewritten(staged: Path):
    assert sorted(p.name for p in staged.glob("*.csv")) == ["B1_Admission.csv", "B1_PrescriptionItem.csv"]


def test_repaired_tables_have_the_header_s_columns(staged: Path, raw_dir: Path):
    for table in ("B1_Admission", "B1_PrescriptionItem"):
        rows = read(staged / f"{table}.csv")
        assert rows[0] == HEADERS[table]
        assert {len(r) for r in rows} == {len(HEADERS[table])}
    motives = [r[-1] for r in read(staged / "B1_Admission.csv")[1:]]
    assert COMMA_MOTIVE in motives
    times = [
        r[HEADERS["B1_PrescriptionItem"].index("Time")] for r in read(staged / "B1_PrescriptionItem.csv")
    ]
    assert "08,14,20" in times
    assert "08\n\n20" in times
    # Every other record is kept as it was, the quoted multi-line note included.
    raw_items = [
        r for r in read(raw_dir / "B1_PrescriptionItem.csv") if len(r) == len(HEADERS["B1_PrescriptionItem"])
    ]
    assert all(r in read(staged / "B1_PrescriptionItem.csv") for r in raw_items)


def test_admissions_are_matched_to_their_patients(tmp_path: Path, raw_dir: Path):
    pairs = prepare(raw_dir, tmp_path)
    assert {int(a): 10 * int(p) + n for a, n, p in pairs.iter_rows()} == SUBJECTS
    assert pairs.height == len(ADMISSIONS)


def test_an_unknown_hospital_stops_the_run(tmp_path: Path, raw_dir: Path):
    raw = copy_with_hospital(raw_dir, tmp_path / "raw", "H9", "H11")
    with pytest.raises(ValueError, match="H11 are not in"):
        prepare(raw, tmp_path / "out")
    # Unless the check is off, as for synthetic data: then it is in network 1.
    pairs = prepare(raw, tmp_path / "out", check_ids=False)
    assert pairs.filter(pl.col("Admission_ID") == "10")["network"].to_list() == [1]


def test_an_admission_under_two_patients_stops_the_run(tmp_path: Path, raw_dir: Path):
    """Hospital H9's exam relabelled H10: the admission's rows then name two patients."""
    raw = copy_with_hospital(raw_dir, tmp_path / "raw", "H9", "H10", tables="B1_Exam")
    with pytest.raises(ValueError, match="more than one patient"):
        prepare(raw, tmp_path / "out")


def test_a_split_elsewhere_stops_the_run(tmp_path: Path):
    src = tmp_path / "t.csv"
    src.write_text("Patient_ID,Admission_ID,Time,Source\r\n1,2,8,X\r\nabc,3\r\n9\r\n")
    with pytest.raises(MalformedRecordError):
        repair_table(src, tmp_path / "out" / "t.csv", "Time")
    assert not (tmp_path / "out" / "t.csv").exists()
