"""Rewrite the release's few malformed CSV records (the first half of the ``brateca_pre_meds`` pre-stage).

BRATECA 1.0 quotes a field only when it holds a double quote, so a comma or a line break inside an
unquoted field splits its record. Two columns hold them:

- ``B1_Admission.Discharge_Motive``, the last column: a few motives contain commas, so their records
  have more fields than the header (4 of 72,085 records in 1.0).
- ``B1_PrescriptionItem.Time``, the administration times: a few contain commas (4 records in 1.0), and a
  few contain line breaks (8 records in 1.0), which split the record into a head that ends in the
  column, blank lines, and a tail that starts in it.

Polars' CSV reader, which MEDS-Extract uses, stops at the first record with too many fields, so the ETL
cannot read these files as released. This stage reads each table of ``REPAIRED_COLUMN`` with Python's
``csv`` module and puts every split record back together: extra fields are joined back into the column
with the commas they were split at, and a record split by line breaks is joined with one ``\\n`` per
break. Every other record is written unchanged. It writes a repaired table into its output directory
only if the table has malformed records; ``convert_to_parquet`` reads a table from there when it is
there and from ``input_dir`` otherwise, so the raw release is never modified.

A malformed record that the column of its table cannot explain (a split elsewhere in the record, or a
repaired record whose ids are not numbers) stops the run rather than shifting the fields of a row.

`BRATECA_MEDS.pre_MEDS` runs it as part of the ``brateca_pre_meds`` pre-stage.
"""

from __future__ import annotations

import csv
import gzip
import logging
import os
from collections import Counter
from collections.abc import Iterator
from pathlib import Path

logger = logging.getLogger(__name__)

#: Raw table (file name without `.csv`) -> the one column whose unquoted commas and line breaks split
#: its records.
REPAIRED_COLUMN = {
    "B1_Admission": "Discharge_Motive",
    "B1_PrescriptionItem": "Time",
}

#: Columns that must hold an integer in every repaired record: a check that the repair put every field
#: back in its column.
ID_COLUMNS = ("Patient_ID", "Admission_ID")


class MalformedRecordError(ValueError):
    """A malformed record that the table's repaired column cannot explain."""


def _open_text(fp: Path):
    opener = gzip.open if fp.suffix == ".gz" else open
    return opener(fp, "rt", encoding="utf-8", newline="")


def find_table(input_dir: Path, table: str) -> Path | None:
    """The raw file of `table` under `input_dir` (`.csv` or `.csv.gz`), or None."""
    for suffix in (".csv", ".csv.gz"):
        fp = input_dir / f"{table}{suffix}"
        if fp.is_file():
            return fp
    return None


def repair_records(
    records: Iterator[list[str]], header: list[str], column: str, counts: Counter | None = None
) -> Iterator[list[str]]:
    """The records of a table with the records split at `column` joined back together.

    Args:
        records: The records after the header, as `csv.reader` splits them.
        header: The table's header.
        column: The column whose unquoted commas and line breaks split records.
        counts: If given, counts the records by what was done to them (`commas`, `line_breaks`,
            `blank_lines`).

    Raises:
        MalformedRecordError: If a malformed record cannot be explained by `column`.

    Examples:
        >>> header = ["id", "time", "source"]
        >>> list(repair_records(iter([["1", "8", "drug"]]), header, "time"))
        [['1', '8', 'drug']]

        Extra fields are commas inside the column:

        >>> list(repair_records(iter([["1", "8", "14", "20", "drug"]]), header, "time"))
        [['1', '8,14,20', 'drug']]

        A short record continues on the next lines; a blank line between is a line break of its own:

        >>> list(repair_records(iter([["1", "8"], [], ["14", "drug"]]), header, "time"))
        [['1', '8\\n\\n14', 'drug']]

        A split elsewhere is not repaired:

        >>> list(repair_records(iter([["1"], ["8", "drug"]]), header, "time"))
        Traceback (most recent call last):
            ...
        BRATECA_MEDS.repair_csv.MalformedRecordError: a record of 1 fields breaks off in column 'id', ...
    """
    counts = Counter() if counts is None else counts
    n, at = len(header), header.index(column)
    pending: list[str] | None = None
    breaks = 0

    def finish(record: list[str]) -> list[str]:
        if len(record) > n:
            extra = len(record) - n
            record = [*record[:at], ",".join(record[at : at + extra + 1]), *record[at + extra + 1 :]]
            counts["commas"] += 1
        if len(record) != n:
            raise MalformedRecordError(f"a record of {len(record)} fields cannot be repaired into {n}")
        return record

    for record in records:
        if pending is None:
            if not record:
                counts["blank_lines"] += 1
                continue
            if len(record) >= n:
                yield finish(record)
                continue
            if len(record) - 1 != at:
                raise MalformedRecordError(
                    f"a record of {len(record)} fields breaks off in column {header[len(record) - 1]!r}, "
                    f"not {column!r}"
                )
            pending, breaks = record, 1
            continue
        if not record:
            breaks += 1
            continue
        pending = [*pending[:-1], pending[-1] + "\n" * breaks + record[0], *record[1:]]
        counts["line_breaks"] += 1
        if len(pending) >= n:
            yield finish(pending)
            pending = None
        elif len(pending) - 1 != at:
            raise MalformedRecordError(f"a record split by a line break continues past column {column!r}")
        else:
            breaks = 1
    if pending is not None:
        raise MalformedRecordError(f"the last record ends after {len(pending)} of {n} fields")


def repair_table(src: Path, dest: Path, column: str) -> Counter:
    """Write `src` with its split records repaired to `dest`, if it has any; return what was repaired.

    Nothing is written when every record of `src` is well formed. The repaired file has the same header,
    and every field that needs it is quoted, so a CSV reader splits it into the header's columns.

    Examples:
        >>> import tempfile
        >>> with tempfile.TemporaryDirectory() as d:
        ...     src, dest = Path(d) / "t.csv", Path(d) / "out" / "t.csv"
        ...     rows = ["Patient_ID,Time,Source", "1,8,14,Drug", "2,8", "", "20,Drug", ""]
        ...     _ = src.write_text("\\r\\n".join(rows))
        ...     counts = repair_table(src, dest, "Time")
        ...     sorted(counts.items()), dest.read_text()
        ([('commas', 1), ('line_breaks', 1), ('records', 2)],
         'Patient_ID,Time,Source\\n1,"8,14",Drug\\n2,"8\\n\\n20",Drug\\n')
        >>> with tempfile.TemporaryDirectory() as d:
        ...     src, dest = Path(d) / "t.csv", Path(d) / "out" / "t.csv"
        ...     _ = src.write_text("Patient_ID,Time\\n1,8\\n")
        ...     dict(repair_table(src, dest, "Time")), dest.exists()
        ({'records': 1}, False)
    """
    counts: Counter = Counter()
    dest.parent.mkdir(parents=True, exist_ok=True)
    tmp = dest.with_name(f".{dest.name}.tmp")
    try:
        with _open_text(src) as fh, tmp.open("w", encoding="utf-8", newline="") as out:
            reader = csv.reader(fh)
            header = next(reader)
            if column not in header:
                # Nothing can be split at a column the table does not have (a table written with
                # only some of the release's columns, as MESSY-synth writes them): it is read as it is,
                # and a malformed record stops the run.
                for record in reader:
                    if len(record) != len(header):
                        raise MalformedRecordError(
                            f"{src.name} has a record of {len(record)} fields for {len(header)} columns, and "
                            f"no column {column!r} to repair it in"
                        )
                    counts["records"] += 1
                return counts
            ids = [header.index(c) for c in ID_COLUMNS if c in header]
            writer = csv.writer(out, lineterminator="\n")
            writer.writerow(header)
            fixed = 0
            for record in repair_records(reader, header, column, counts):
                counts["records"] += 1
                writer.writerow(record)
                repaired = counts["commas"] + counts["line_breaks"]
                if repaired != fixed:
                    fixed = repaired
                    bad = [header[i] for i in ids if not record[i].strip().isdigit()]
                    if bad:
                        raise MalformedRecordError(
                            f"{src.name}: a repaired record has non-numeric {bad}; "
                            f"the split is not in {column!r}"
                        )
        if counts["commas"] or counts["line_breaks"] or counts["blank_lines"]:
            os.replace(tmp, dest)
    finally:
        tmp.unlink(missing_ok=True)
    return counts


def repair_release(input_dir: Path, output_dir: Path) -> dict[str, Counter]:
    """Repair every table of `REPAIRED_COLUMN` found in `input_dir` into `output_dir`."""
    results = {}
    for table, column in REPAIRED_COLUMN.items():
        src = find_table(input_dir, table)
        if src is None:
            logger.warning(f"{table}: not in {input_dir}; nothing to repair")
            continue
        counts = repair_table(src, output_dir / f"{table}.csv", column)
        results[table] = counts
        if counts["commas"] or counts["line_breaks"] or counts["blank_lines"]:
            logger.info(
                f"{table}: repaired {counts['commas']} record(s) split by commas and {counts['line_breaks']} "
                f"split by line breaks in {column}, dropped {counts['blank_lines']} blank line(s); "
                f"wrote {counts['records']} records to {output_dir / f'{table}.csv'}"
            )
        else:
            logger.info(f"{table}: all {counts['records']} records are well formed; read as released")
    return results
