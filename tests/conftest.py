"""A tiny, fully synthetic BRATECA-shaped input, shared by the tests.

The four tables the spec reads, with the release's exact headers and its CSV dialect: CRLF line ends,
a field quoted only when it needs it, and the release's malformed records, which the `brateca_pre_meds`
pre-stage repairs: an unquoted comma in `B1_Admission.Discharge_Motive`, and unquoted commas and line
breaks in `B1_PrescriptionItem.Time`. Hospital H10 writes its discharges as dates at midnight, as in the
release. The admissions are at hospitals of every network of `BRATECA_MEDS.pre_MEDS.NETWORK` (one
prescription at another hospital of its admission's network), and one `Patient_ID` is at H1 and at H10,
where it is two patients. None of the values come from the real dataset.
"""

import csv
import io
from pathlib import Path

import polars as pl
import pytest
from sumeds.testing import run_cli

from BRATECA_MEDS.pre_MEDS import NETWORK

SPEC = "BRATECA"

HEADERS = {
    "B1_Admission": [
        "Hospital_ID", "Patient_ID", "Admission_ID", "Birth_Date", "Admission_Date", "Skin_Color", "Sex",
        "Weight", "Height", "Discharge_Date", "Discharge_Motive",
    ],
    "B1_Exam": ["Hospital_ID", "Patient_ID", "Admission_ID", "Exam_Name", "Exam_Date", "Value", "Unit"],
    "B1_Prescription": [
        "Hospital_ID", "Patient_ID", "Admission_ID", "Prescription_ID", "Public", "Surgical", "IC",
        "Obstetrics", "Emergency", "Ambulatory", "COVID-19", "Prescription_Date", "Expiration_Date",
        "Pharmacy_Assessment", "Assessment_Date", "Allergy", "Alerts", "Prescription_Score", "Score_One",
        "Score_Two", "Score_Three", "Antibiotics", "High_Alert", "Controlled", "Not_Default", "Tube",
        "Different_Drugs", "Alert_Exams", "Interventions", "Complications",
    ],
    "B1_PrescriptionItem": [
        "Hospital_ID", "Patient_ID", "Admission_ID", "Prescription_ID", "Drug_Name", "Dosage",
        "Daily_Frequency", "Administration_Route", "Note", "Normalized_Dosage", "Time", "Source",
        "Suspension_Date", "(Solution)_Group", "(Solution)_at_Medical_Discretion", "(Solution)_Steps",
        "(Solution)_Hour", "(Solution)_App_Time", "(Solution)_Dosage", "(Solution)_Unit",
        "Administration_Period", "Allergy", "Tube", "(Intervention)_Date", "(Intervention)_Note",
        "(Intervention)_Status", "(Intervention)_Update", "(Intervention)_Motive", "(Intervention)_Error",
        "(Intervention)_Cost",
    ],
    "B1_ClinicalNote_demo": [
        "Hospital_ID", "Patient_ID", "Admission_ID", "Note_Date", "Note_Text", "Notetaker_Position",
    ],
}  # fmt: skip

# Admission -> Patient_ID: patients 101 and 102 have two admissions each at H1, and admission 12 is of
# another patient 101, at H10.
ADMISSIONS = {1: 101, 2: 101, 3: 102, 4: 102, **{a: 100 + a - 2 for a in range(5, 12)}, 12: 101}
N_ADMISSIONS = len(ADMISSIONS)
# Admission -> hospital: H1 but for one admission at each of H8 and H9, and two at H10.
HOSPITALS = {9: "H8", 10: "H9", 11: "H10", 12: "H10"}
# Hospital H10 writes its discharges as dates (00:00:00).
H10_ADMISSIONS = {11, 12}
# Admission 4's prescription is written at H3, in H1's network.
PRESCRIPTION_HOSPITALS = {4: "H3"}


def hospital(adm: int) -> str:
    return HOSPITALS.get(adm, "H1")


# Admission -> MEDS subject: the patient, `10 * Patient_ID + network`.
SUBJECTS = {adm: 10 * patient + NETWORK[hospital(adm)] for adm, patient in ADMISSIONS.items()}
N_SUBJECTS = len(set(SUBJECTS.values()))

COMMA_MOTIVE = "ALTA, A PEDIDO, DO PACIENTE"  # unquoted in the raw file: split into three fields
MOTIVES = {1: "ALTA MELHORADO", 2: "Óbito", 3: COMMA_MOTIVE, 4: "ALTA DA PUERPERA COM ÓBITO FETAL"}
DEATH_ADMISSIONS = {2}


def admission_rows() -> list[list[str]]:
    rows = []
    for adm, patient in ADMISSIONS.items():
        day = 1 + adm
        h10 = adm in H10_ADMISSIONS
        # The patient's birth date, sex and skin color, alike on each of its admissions.
        subject = SUBJECTS[adm]
        rows.append([
            hospital(adm), str(patient), str(adm), f"19{subject % 60 + 20}-06-15",
            f"2028-03-{day:02d} {'09' if h10 else '10'}:15:00.000",
            ["Branca", "Parda", "Sem Informação"][subject % 3], "F" if subject % 2 else "M",
            {1: "72.5", 2: "0"}.get(adm, ""), {1: "170.0"}.get(adm, ""),
            f"2028-03-{day:02d} 00:00:00.000" if h10 else f"2028-03-{day + 3:02d} 14:30:00.000",
            MOTIVES.get(adm, "Alta"),
        ])  # fmt: skip
    return rows


def exam_rows() -> list[list[str]]:
    def exam(adm, name, value, unit, hour=12):
        when = f"2028-03-{1 + adm:02d} {hour}:00:00.000"
        return [hospital(adm), str(ADMISSIONS[adm]), str(adm), name, when, value, unit]

    return [
        exam(1, "Creatinina", "1.1", "mg/dL"),
        exam(2, "Creatinina", "0.9", "mg/dl"),
        exam(3, "Hemoglobina", "12.5", "g/dL"),
        exam(3, " Hemoglobina ", "12.9", "g/dL", hour=13),  # padded: the same code
        exam(4, "Proteina C reativa", "8.0", " "),
        exam(5, "Gasometria pH", "7.4", ""),
        *(exam(a, "Sodio", "140.0", "mEq/L") for a in range(6, 13)),
    ]


def prescription_rows() -> list[list[str]]:
    rows = []
    for adm in ADMISSIONS:
        flags = ["FALSE"] * 7  # Public, Surgical, IC, Obstetrics, Emergency, Ambulatory, COVID-19
        flags[{1: 2, 2: 0, 3: 6}.get(adm, 4)] = "TRUE"
        day = 1 + adm
        rows.append([
            PRESCRIPTION_HOSPITALS.get(adm, hospital(adm)), str(ADMISSIONS[adm]), str(adm), str(1000 + adm),
            *flags,
            f"2028-03-{day:02d} 11:00:00.000", f"2028-03-{day + 1:02d} 11:00:00.000",
            "s" if adm == 1 else "0", f"2028-03-{day:02d} 15:00:00.000", "0", "0", str(adm % 4), "0", "0",
            "0", "0", "0", "0", "0", "0", "0", "0", "0", "0",
        ])  # fmt: skip
    return rows


def item(adm: int, name: str, source: str, **cols: str) -> list[str]:
    row = dict.fromkeys(HEADERS["B1_PrescriptionItem"], "")
    row.update({
        "Hospital_ID": hospital(adm), "Patient_ID": str(ADMISSIONS[adm]), "Admission_ID": str(adm),
        "Prescription_ID": str(1000 + adm), "Drug_Name": name, "Dosage": "1.0", "Daily_Frequency": "4.0",
        "Administration_Route": "IV", "Note": "", "Normalized_Dosage": "500.0", "Time": "06",
        "Source": source, "Administration_Period": "1", "Allergy": "" if adm in H10_ADMISSIONS else "N",
    })  # fmt: skip
    row.update(cols)
    return list(row.values())


ITEMS = [
    # A multi-line note, quoted as the release quotes it.
    item(1, "Dipirona 500 mg/mL", "Medicamentos", Note="Diluir: SF\r\r\nCorrer em 30 min"),
    item(1, "Soro fisiologico 0,9%", "Soluções", Administration_Route="Intravenosa infusao"),
    item(2, "Hemograma completo", "Proced/Exames", Administration_Route=""),
    item(3, "Dieta branda", "Dieta"),
    item(4, "Dieta liquida", "Dietas"),
    item(5, "Omeprazol 40 mg", "Medicamentos", Suspension_Date="2028-03-07 08:00:00.000"),
    item(6, "Cefalexina 500 mg", "Medicamentos", Allergy="S"),
    item(
        7,
        "Enoxaparina 40 mg",
        "Medicamentos",
        **{
            "(Intervention)_Date": "2028-03-08 16:00:00.000",
            "(Intervention)_Status": "a",
            "(Intervention)_Update": "2028-03-08 17:00:00.000",
            "(Intervention)_Motive": "Dose acima da usual",
            "(Intervention)_Error": "true",
            "(Intervention)_Cost": "false",
            "(Intervention)_Note": "Sugerido ajuste",
        },
    ),
    # Without a name: left out.
    item(8, "", "Medicamentos"),
    *(item(a, "Paracetamol 750 mg", "Medicamentos", Administration_Route="VO") for a in range(9, 13)),
]
# Raw records the release writes unquoted, and that the pre-stage must repair: (item, Time as written).
COMMA_TIME_ITEM = item(9, "Metoclopramida 10 mg", "Medicamentos")
BROKEN_TIME_ITEM = item(10, "Ondansetrona 8 mg", "Medicamentos")
TIME_AT = HEADERS["B1_PrescriptionItem"].index("Time")


# The demo of clinical notes (the opt-in spec BRATECA_with_text): two notes of admission 1, one with the
# notetaker's position blank, as most are in the release's demo.
NOTE_ROWS = [
    [
        "H1",
        "101",
        "1",
        "2028-03-02 18:00:00.000",
        "Paciente estavel.\r\nSem queixas, segue em observacao.",
        "",
    ],
    ["H1", "101", "1", "2028-03-03 08:30:00.000", "Evolucao de enfermagem.", "Enfermeiro"],
]


def _quoted(row: list[str]) -> str:
    out = io.StringIO()
    csv.writer(out, lineterminator="\r\n").writerow(row)
    return out.getvalue()


def _unquoted(row: list[str]) -> str:
    return ",".join(row) + "\r\n"


def write_synthetic_input(root: Path) -> None:
    """The synthetic release, as CSV files under `root`."""
    root.mkdir(parents=True, exist_ok=True)
    tables = {
        "B1_Admission": [_unquoted(r) if r[-1] == COMMA_MOTIVE else _quoted(r) for r in admission_rows()],
        "B1_Exam": [_quoted(r) for r in exam_rows()],
        "B1_Prescription": [_quoted(r) for r in prescription_rows()],
        "B1_PrescriptionItem": [
            *(_quoted(r) for r in ITEMS),
            # Commas inside Time split the record into extra fields.
            _unquoted([*COMMA_TIME_ITEM[:TIME_AT], "08,14,20", *COMMA_TIME_ITEM[TIME_AT + 1 :]]),
            # Line breaks inside Time split it into a head, a blank line and a tail.
            _unquoted([*BROKEN_TIME_ITEM[:TIME_AT], "08\r\n\r\n20", *BROKEN_TIME_ITEM[TIME_AT + 1 :]]),
        ],
        "B1_ClinicalNote_demo": [_quoted(r) for r in NOTE_ROWS],
    }
    for name, lines in tables.items():
        with (root / f"{name}.csv").open("w", encoding="utf-8", newline="") as fh:
            fh.write(_quoted(HEADERS[name]))
            fh.writelines(lines)


@pytest.fixture(scope="session")
def raw_dir(tmp_path_factory) -> Path:
    raw = tmp_path_factory.mktemp("raw")
    write_synthetic_input(raw)
    return raw


@pytest.fixture(scope="session")
def meds_output(tmp_path_factory, raw_dir: Path) -> Path:
    """The plain ETL: every stage but `sumeds_enrich`."""
    output_dir = tmp_path_factory.mktemp("plain") / "MEDS_cohort"
    run_cli(
        "meds-extract-run",
        f"spec={SPEC}",
        f"output_dir={output_dir}",
        "do_download=false",
        f"input_dir={raw_dir}",
        "skip_stages=[sumeds_enrich]",
    )
    return output_dir


@pytest.fixture(scope="session")
def data(meds_output: Path) -> pl.DataFrame:
    return pl.concat(
        [pl.read_parquet(fp) for fp in (meds_output / "data").rglob("*.parquet")], how="diagonal_relaxed"
    )
