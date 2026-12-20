"""The ``brateca_pre_meds`` pre-stage: the repaired tables the spec reads, and a check of its subjects.

The MESSY spec (`event_configs.yaml`) reads BRATECA's tables as released and turns their rows into
events. Before ``convert_to_parquet`` runs, this stage:

- **Repairs the tables.** A few records of ``B1_Admission`` and ``B1_PrescriptionItem`` are split by
  unquoted commas and line breaks, which polars' CSV reader cannot read (`BRATECA_MEDS.repair_csv`).
  ``convert_to_parquet`` reads a table from this stage's output directory when it is there, and from
  ``input_dir`` otherwise.
- **Checks the ids the subject is built from.** A MEDS subject of this ETL is a patient: `Patient_ID`
  within its hospital network, ``10 * Patient_ID + network`` (`NETWORK`; README, "Subjects are
  patients"), which the spec computes on every row. The stage stops the run when a row names a hospital
  that `NETWORK` does not list, whose patients the spec would otherwise merge with network 1's, or when
  the rows of an admission name more than one patient, whose events would then be split between
  subjects. MEDS-Extract splits the subjects, so all admissions of a patient share a split.

With the option `with_text`, which the opt-in spec `BRATECA_with_text` sets, it also stages the clinical
notes (`stage_notes`) and checks their ids with the others. With `check_ids: false` the checks only log
what they find: for synthetic data, whose ids are made up table by table (the synthetic-etl workflow).

The spec declares it::

    etl:
      pre_stages:
        - brateca_pre_meds
"""

from __future__ import annotations

import logging
import shutil
from pathlib import Path

import polars as pl
from MEDS_transforms.stages import Stage

from .repair_csv import REPAIRED_COLUMN, find_table, repair_release, repair_table

logger = logging.getLogger(__name__)

STAGE_NAME = "brateca_pre_meds"

#: Every raw table the spec reads; each has the `Hospital_ID`, `Patient_ID` and `Admission_ID` columns.
TABLES = ("B1_Admission", "B1_Exam", "B1_Prescription", "B1_PrescriptionItem")

#: The clinical notes, which only the opt-in spec `BRATECA_with_text` reads (option `with_text`), under the
#: name that spec reads them by. Release 1.0 ships only a demo of them (`NOTES_DEMO`); a release with the full
#: notes is expected to call them `NOTES`, and the stage prefers that file when both are there.
NOTES = "B1_ClinicalNote"
NOTES_DEMO = "B1_ClinicalNote_demo"
#: The notes' free-text column, in which a malformed record would be split.
NOTES_TEXT_COLUMN = "Note_Text"

#: Hospital label -> its network: the hospitals that number their patients alike. In release 1.0 a
#: `Patient_ID` shared by two of H1 to H7 is one person (their records agree on the birth date), while one
#: that H8, H9 or H10 shares with another hospital is a different person (they never agree). The spec's
#: `_defaults.subject_id` writes the same mapping; tests/e2e_synthetic_test.py checks that they agree.
NETWORK = {**{f"H{i}": 1 for i in range(1, 8)}, "H8": 2, "H9": 3, "H10": 4}


def admission_patients(tables: dict[str, Path], check_ids: bool = True) -> pl.DataFrame:
    """Every admission of the tables with its patient: (`Admission_ID`, network, `Patient_ID`).

    The ids are read from every table as text, stripped, and kept as text; a hospital that `NETWORK` does
    not list is in network 1, as in the spec.

    Raises:
        ValueError: With `check_ids`, if a row names a hospital that `NETWORK` does not list, or if the
            rows of an admission name more than one patient. Without, it logs them.

    Examples:
        >>> import tempfile
        >>> with tempfile.TemporaryDirectory() as d:
        ...     a, b = Path(d) / "a.csv", Path(d) / "b.csv"
        ...     _ = a.write_text("Hospital_ID,Patient_ID,Admission_ID,x\\nH1,7,1,u\\nH10,7,2,v\\n")
        ...     _ = b.write_text("Hospital_ID,Patient_ID,Admission_ID\\nH3,7,1\\nH9,8,3\\n")
        ...     admission_patients({"a": a, "b": b}).rows()
        [('1', 1, '7'), ('2', 4, '7'), ('3', 3, '8')]

        An admission written at H1 with a prescription at H3 is one patient's; one recorded under two
        patients, or at a hospital `NETWORK` does not list, stops the run:

        >>> with tempfile.TemporaryDirectory() as d:
        ...     a = Path(d) / "a.csv"
        ...     _ = a.write_text("Hospital_ID,Patient_ID,Admission_ID\\nH1,7,1\\nH9,7,1\\n")
        ...     admission_patients({"a": a})
        Traceback (most recent call last):
            ...
        ValueError: 1 admission(s) are recorded under more than one patient, e.g. Admission_ID 1
        >>> with tempfile.TemporaryDirectory() as d:
        ...     a = Path(d) / "a.csv"
        ...     _ = a.write_text("Hospital_ID,Patient_ID,Admission_ID\\nH11,7,1\\n")
        ...     admission_patients({"a": a})
        Traceback (most recent call last):
            ...
        ValueError: Hospital(s) H11 are not in BRATECA_MEDS.pre_MEDS.NETWORK: ...
    """
    ids = [pl.col(c).str.strip_chars() for c in ("Hospital_ID", "Patient_ID", "Admission_ID")]
    rows = pl.concat([pl.scan_csv(fp, infer_schema=False).select(ids).unique() for fp in tables.values()])
    rows = rows.unique().collect()
    unknown = sorted(set(rows["Hospital_ID"].drop_nulls()) - set(NETWORK))
    if unknown:
        message = (
            f"Hospital(s) {', '.join(unknown[:5])}{' …' if len(unknown) > 5 else ''} are not in "
            "BRATECA_MEDS.pre_MEDS.NETWORK: their patients would be merged with those of network 1. "
            "Add them to NETWORK and to the spec's _defaults.subject_id."
        )
        if check_ids:
            raise ValueError(message)
        logger.warning(message)
    pairs = (
        rows.select(
            "Admission_ID",
            network=pl.col("Hospital_ID").replace_strict(NETWORK, default=1, return_dtype=pl.Int64),
            Patient_ID=pl.col("Patient_ID"),
        )
        .unique()
        .drop_nulls("Admission_ID")
    )
    ambiguous = pairs.filter(pl.col("Admission_ID").is_duplicated())["Admission_ID"].unique().sort()
    if len(ambiguous):
        message = (
            f"{len(ambiguous)} admission(s) are recorded under more than one patient, "
            f"e.g. Admission_ID {ambiguous[0]}"
        )
        if check_ids:
            raise ValueError(message)
        logger.warning(message)
    return pairs.sort("Admission_ID")


def stage_notes(input_dir: Path, output_dir: Path) -> Path:
    """The clinical notes, staged as `NOTES` for the spec: the full file, else the demo; return its path.

    A file named `NOTES` that is well formed is read where it is. The demo is written into `output_dir`
    under that name, and so is either file with records split in `Note_Text`, repaired.

    Raises:
        FileNotFoundError: If the release has neither notes file.

    Examples:
        >>> import tempfile
        >>> with tempfile.TemporaryDirectory() as d:
        ...     raw, out = Path(d) / "raw", Path(d) / "out"
        ...     raw.mkdir()
        ...     _ = (raw / "B1_ClinicalNote_demo.csv").write_text('Admission_ID,Note_Text\\n1,"a, b"\\n')
        ...     staged = stage_notes(raw, out)
        ...     staged == out / "B1_ClinicalNote.csv", staged.read_text()
        (True, 'Admission_ID,Note_Text\\n1,"a, b"\\n')
    """
    src = find_table(input_dir, NOTES) or find_table(input_dir, NOTES_DEMO)
    if src is None:
        raise FileNotFoundError(
            f"No {NOTES}.csv or {NOTES_DEMO}.csv under {input_dir}: the spec BRATECA_with_text reads the "
            "clinical notes."
        )
    dest = output_dir / f"{NOTES}.csv"
    counts = repair_table(src, dest, NOTES_TEXT_COLUMN)
    if not dest.exists() and src.name != dest.name:
        if src.suffix == ".gz":
            raise ValueError(f"{src.name}: a compressed demo of the notes is not supported")
        dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(src, dest)
    staged = dest if dest.exists() else src
    logger.info(f"Clinical notes: {counts['records']} records of {src.name}, read from {staged}")
    return staged


def prepare(
    input_dir: Path, output_dir: Path, with_text: bool = False, check_ids: bool = True
) -> pl.DataFrame:
    """Repair the tables of the release in `input_dir` into `output_dir`, check their ids, and return every
    admission with its patient (`admission_patients`).

    With `with_text`, the clinical notes are staged too (`stage_notes`), and their ids checked.
    """
    input_dir, output_dir = Path(input_dir), Path(output_dir)
    missing = [t for t in TABLES if find_table(input_dir, t) is None]
    if missing:
        raise FileNotFoundError(
            f"No {', '.join(missing)} under {input_dir}. Point input_dir at the BRATECA release folder."
        )
    repair_release(input_dir, output_dir)
    tables = {}
    for table in TABLES:
        repaired = output_dir / f"{table}.csv"
        if table in REPAIRED_COLUMN and repaired.exists():
            tables[table] = repaired
        else:
            tables[table] = find_table(input_dir, table)
    if with_text:
        tables[NOTES] = stage_notes(input_dir, output_dir)
    pairs = admission_patients(tables, check_ids=check_ids)
    patients = pairs.select("network", "Patient_ID").unique()
    logger.info(
        f"{pairs.height} admissions of {patients.height} patients (subjects): "
        + ", ".join(f"network {n}: {c}" for n, c in sorted(patients["network"].value_counts().iter_rows()))
    )
    return pairs


@Stage.register(
    stage_name=STAGE_NAME, is_metadata=False, default_config={"with_text": False, "check_ids": True}
)
def main(cfg) -> None:
    """Write the repaired tables of the release in ``input_dir`` and check its ids."""
    if cfg.worker != 0:
        return
    prepare(
        Path(cfg.input_dir),
        Path(cfg.stage_cfg.output_dir),
        with_text=bool(cfg.stage_cfg.with_text),
        check_ids=bool(cfg.stage_cfg.check_ids),
    )
