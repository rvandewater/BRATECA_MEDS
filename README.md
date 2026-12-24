# BRATECA MEDS Extraction ETL

[![PyPI - Version](https://img.shields.io/pypi/v/BRATECA-MEDS)](https://pypi.org/project/BRATECA-MEDS/)
[![tests](https://github.com/rvandewater/BRATECA_MEDS/actions/workflows/tests.yaml/badge.svg)](https://github.com/rvandewater/BRATECA_MEDS/actions/workflows/tests.yaml)
[![synthetic-etl](https://github.com/rvandewater/BRATECA_MEDS/actions/workflows/synthetic-etl.yaml/badge.svg)](https://github.com/rvandewater/BRATECA_MEDS/actions/workflows/synthetic-etl.yaml)
[![code-quality](https://github.com/rvandewater/BRATECA_MEDS/actions/workflows/code-quality-main.yaml/badge.svg)](https://github.com/rvandewater/BRATECA_MEDS/actions/workflows/code-quality-main.yaml)
![python](https://img.shields.io/badge/-Python_3.11--3.13-blue?logo=python&logoColor=white)
[![license](https://img.shields.io/badge/License-MIT-green.svg?labelColor=gray)](https://github.com/rvandewater/BRATECA_MEDS#license)
[![DOI](https://zenodo.org/badge/DOI/10.5281/zenodo.25602525.svg)](https://doi.org/10.5281/zenodo.25602525)

An ETL to extract the BRATECA (Brazilian Tertiary Care Dataset) into the MEDS format. Built on [MEDS-Extract](https://github.com/mmcdermott/MEDS_extract), with
code metadata enriched by [suMEDS](https://github.com/rvandewater/suMEDS).

[BRATECA](https://physionet.org/content/brateca/1.0/) (BRAzilian TErtiary CAre dataset) holds the
admissions of adult patients with a prescription, at 10 hospitals in two Brazilian states, during nine
months of 2020–2021 (dates shifted 5 to 10 years forward): 72,085 admissions of 52,995 patients in v1.0,
with their laboratory results, prescriptions and prescription items, and the pharmacists' interventions
flagged by the NoHarm.ai decision support system. It was collected and deidentified by the
[Institute for Artificial Intelligence in Healthcare (NoHarm.ai)](https://noharm.ai/en) and is
distributed by PhysioNet under credentialed access: a PhysioNet account with CITI training and the
project's signed data use agreement (PhysioNet Credentialed Health Data License 1.5.0). The release is
described in [Consoli et al., LREC 2022](https://aclanthology.org/2022.lrec-1.602/); its Table 2 is the
column dictionary. Free text is left out by default and converted by the opt-in spec `BRATECA_with_text`
(see "Free text (opt-in)").

**Versions.** This ETL targets v1.0 (DOI [10.13026/cmab-j041](https://doi.org/10.13026/cmab-j041)). The only
release note of [v1.1](https://physionet.org/content/brateca/1.1/) (2022-07-14, DOI
[10.13026/ay8n-qf21](https://doi.org/10.13026/ay8n-qf21)) is an access change: "Contributor Review", under the
PhysioNet Contributor Review Health Data License 1.5.0, where the data contributors also review each
project. Its pages describe the same tables and methods, but the files of v1.1 have not been compared with
v1.0's here.

## Usage

```bash
pip install BRATECA-MEDS
meds-extract-run spec=BRATECA output_dir=$MEDS_OUTPUT_DIR
```

The raw data is downloaded from PhysioNet with the credentials of an account that has access to the
project:

```bash
export DATASET_DOWNLOAD_USERNAME="your-physionet-username" DATASET_DOWNLOAD_PASSWORD="your-physionet-password"
meds-extract-run spec=BRATECA output_dir=$MEDS_OUTPUT_DIR
```

To run on a release you already have (the folder with `B1_Admission.csv`, `B1_Exam.csv`,
`B1_Prescription.csv` and `B1_PrescriptionItem.csv`), add `do_download=false input_dir=$RAW_INPUT_DIR`.
The whole release (1.6 GB) converts in about a minute on a laptop.
The output is a MEDS dataset (`data/` and `metadata/`, per the
[MEDS standard](https://medical-event-data-standard.github.io/)), with the dataset name and version
recorded in `metadata/dataset.json`.

## How this ETL is defined

The whole ETL is one MESSY file,
[`src/BRATECA_MEDS/event_configs.yaml`](src/BRATECA_MEDS/event_configs.yaml): `etl:` holds
the run settings and the post-stages, every other top-level key except `_defaults` and `sources` is a
raw table whose rows become MEDS events, and `sources:` says where the raw data lives. The
`MEDS_extract.pipelines` entry point in `pyproject.toml` registers it as `BRATECA`, and
MEDS-Extract's `meds-extract-run` does the rest. The reasons for each modelling choice, and the choices
that were tried and replaced, are in [`DESIGN.md`](DESIGN.md).

Before the canonical stages, the spec runs this package's one piece of code, the `brateca_pre_meds`
pre-stage ([`src/BRATECA_MEDS/pre_MEDS.py`](src/BRATECA_MEDS/pre_MEDS.py), registered in
`pyproject.toml`'s `MEDS_transforms.stages`). It writes into its own output directory, never into the
raw release:

- the two tables with malformed records, repaired ([`repair_csv.py`](src/BRATECA_MEDS/repair_csv.py);
    see "Data notes"), which `convert_to_parquet` reads in place of the raw ones.

It also checks the ids the subject is built from (see "Subjects are patients") and stops the run when a
row names a hospital it does not know or an admission is recorded under two patients.

After the canonical stages, the spec runs, in this order:

1. `sumeds_link_unit_siblings` (with `link_single_units`): codes that differ only in their unit get the
    code without it as a parent;
2. `sumeds_normalize_units`: every `unit` in UCUM;
3. `sumeds_enrich`: vocabulary tags, titles and parents (see below; BRATECA's rules are empty).

## Subjects are patients

A MEDS subject of this ETL is one **patient**, with all their admissions on one timeline. The subject id is
`10 * Patient_ID + network`, because a `Patient_ID` is only unique within a hospital network:

| Network | Hospitals | Admissions (v1.0) |
| ------- | --------- | ----------------- |
| 1       | H1 to H7  | 45,939            |
| 2       | H8        | 9                 |
| 3       | H9        | 12,017            |
| 4       | H10       | 14,120            |

Hospitals H1 to H7 number their patients alike: when two of them record one `Patient_ID`, the records give
the same birth date (for 98–100% of the ids each pair of them shares; 0.2% of the patients with two
admissions at one hospital have two birth dates). A
`Patient_ID` that H9 or H10 shares with any other hospital never has the same birth date: it is a different
person. H8 shares no id. Taken this way, v1.0 has 52,995 patients, close to the 52,973 the paper reports
(52,785 distinct `Patient_ID` numbers). Every row of an admission is at a hospital of its network (39,590
prescriptions are written at another hospital than the admission's, always of the same network), and
the `brateca_pre_meds` pre-stage checks both, so all the events of an admission belong to one subject. The
admission is on every event but the patient's birth and static demographics, as `admission_id`.

**One timeline per patient.** The release's
[date anonymizer](https://github.com/noharm-ai/brateca/blob/c088600f9c1b4d7e561cd22922b2ecc0d90e54a1/B1%20Date%20Anonymizer.ipynb)
shifts every date (birth included) by one random offset per `Patient_ID`, 260 to 521 whole weeks, so a
patient's admissions keep their order and spacing, and ages are exact. The paper says instead that each
admission was shifted on its own and that a patient's admissions keep no temporal relation (Consoli et
al., section 4.2); the release contradicts it: every patient's admissions fall within 271 days of each
other, the extraction window, which independent offsets of up to five years would almost never give. Of
the 19,090 pairs of consecutive stays of a patient in v1.0, 14,064 start within 30 days of the previous
discharge and 877 overlap it.

**Splits.** MEDS-Extract splits the subjects 80/10/10 into `train`, `tuning` and `held_out`, so all the
admissions of a patient are in one split.

## Events

Codes keep the release's own (Portuguese) names (see "Padded names" below). Times are the release's
shifted timestamps.

| Code                                                    | Source (table, column)                    | Time                                   | Value / extra columns                                                             |
| ------------------------------------------------------- | ----------------------------------------- | -------------------------------------- | --------------------------------------------------------------------------------- |
| `MEDS_BIRTH`                                            | `B1_Admission.Birth_Date`                 | birth date                             |                                                                                   |
| `SEX//<sex>`                                            | `B1_Admission.Sex`                        | static                                 |                                                                                   |
| `SKIN_COLOR//<raça/cor>`                                | `B1_Admission.Skin_Color`                 | static                                 |                                                                                   |
| `HOSPITAL_ADMISSION`                                    | `B1_Admission.Admission_Date`             | admission                              | `hospital_id`                                                                     |
| `WEIGHT`, `HEIGHT`                                      | `B1_Admission.Weight`, `Height`           | admission                              | kg, cm                                                                            |
| `HOSPITAL_DISCHARGE//<motive>`                          | `B1_Admission.Discharge_Motive`           | `Discharge_Date`                       |                                                                                   |
| `MEDS_DEATH`                                            | `Discharge_Motive` beginning with óbito   | `Discharge_Date`                       |                                                                                   |
| `LAB//<exam>//<unit>` (`UNK` without a unit)            | `B1_Exam.Exam_Name`, `Unit`               | `Exam_Date`                            | `Value`                                                                           |
| `PRESCRIPTION`                                          | `B1_Prescription`                         | `Prescription_Date`                    | NoHarm outlier score; `prescription_id`, `hospital_id`                            |
| `WARD//<category>`                                      | `Public`, `Surgical`, `IC`, … flags       | `Prescription_Date`                    | `prescription_id`                                                                 |
| `PHARMACY_ASSESSMENT`                                   | `Pharmacy_Assessment` = `s`               | `Assessment_Date`                      | `prescription_id`                                                                 |
| `<KIND>//<name>`                                        | `B1_PrescriptionItem.Drug_Name`, `Source` | the prescription's `Prescription_Date` | `Normalized_Dosage`; `dose`, `daily_frequency`, `route`, `prescription_id`        |
| `<KIND>_SUSPENSION//<name>`                             | `Suspension_Date`                         | `Suspension_Date`                      | `prescription_id`                                                                 |
| `ALLERGY//<KIND>//<name>`                               | `Allergy` = `S`                           | the prescription's `Prescription_Date` | `prescription_id`                                                                 |
| `PHARMACIST_INTERVENTION//<motive>` (`UNK` without one) | `(Intervention)_Motive`                   | `(Intervention)_Date`                  | text: status letter; `intervention_error`, `intervention_cost`, `prescription_id` |

`<KIND>` is the item's `Source`: `MEDICATION` (Medicamentos), `SOLUTION` (Soluções), `PROCEDURE`
(Proced/Exames) or `DIET` (Dieta, Dietas). `WARD//<category>` is one of `PUBLICLY_FUNDED`, `SURGICAL`,
`INTENSIVE_CARE`, `OBSTETRICS`, `EMERGENCY`, `AMBULATORY` and `COVID-19`, BRATECA's labels for the
prescribing ward ("normal" wards have none).

Every event but `MEDS_BIRTH`, `SEX` and `SKIN_COLOR` also carries its `admission_id`. A patient's birth,
sex and skin color are recorded on each admission; they agree but for a few patients (26 with two birth
dates, 29 with two sexes, 304 with two skin colors in v1.0), who get both.

`metadata/dataset.json` lists `admission_id` and `prescription_id` as `raw_source_id_columns`, and
`hospital_id` (`H1` to `H10`, the release's labels) as a `site_id_columns` entry; the hospital of a
prescription differs from the admission's on 39,590 prescriptions.

## Code metadata

Every code is described in `metadata/codes.parquet` from the release itself (each event's
`_metadata: _self:` block, which names the source table and column), and numeric codes carry their
`unit`. The release ships no code dictionary and no standard vocabulary, so a description restates the
column's meaning from the paper's Table 2 and the code's own name.

- **Units.** A lab's unit is the row's `Unit`, which is also the code's last part (13 of the 66 exams are
    recorded in more than one unit, `mg/dL` and `mg/dl` among them); `sumeds_normalize_units` writes it in
    UCUM and keeps the spelling as recorded in `unit_source_value`. Weight and height have no recorded
    unit; their values (median 75 and 167, 1st to 99th percentile 42–130 and 147–190) are kilograms and
    centimetres. The units of `Dosage` and `Normalized_Dosage` are not in the release, so item codes carry
    none.
- **Parents.** `sumeds_link_unit_siblings` gives every `LAB//<exam>//<unit>` the stem `LAB//<exam>` as a
    parent, and the stem a row of its own, described as the exam without a unit. No other code has a
    parent.

## Enriching code metadata with suMEDS

External-ontology work lives in [suMEDS](https://github.com/rvandewater/suMEDS), not in this ETL. The
package ships its rules,
[`src/BRATECA_MEDS/sumeds_rules.yaml`](src/BRATECA_MEDS/sumeds_rules.yaml), registered in
suMEDS's `sumeds.rules` entry-point group under the spec's name, `BRATECA`, so
`--rules BRATECA` works for any suMEDS command, and the spec's `sumeds_enrich` stage applies
them.

`metadata/dataset.json` says whether a build is enriched: `sumeds_enrichment.enriched` is `true` (with
the rules, pack source and coverage) or `false` (with the error and the `retry` command):

```bash
jq .sumeds_enrichment.enriched $MEDS_OUTPUT_DIR/metadata/dataset.json
```

Enrichment soft-fails: without internet access, say, the ETL still succeeds with
`metadata/codes.parquet` as MEDS-Extract wrote it. The warning, with the command that finishes the
enrichment, is in `$MEDS_OUTPUT_DIR/.logs/pipeline.log`. Running `meds-extract-run` again does not retry
the stage; `suMEDS-enrich` does:

```bash
suMEDS-enrich $MEDS_OUTPUT_DIR
# Air-gapped: from a copy of the sumeds-ontologies packs directory
suMEDS-enrich $MEDS_OUTPUT_DIR --ontology-source /path/to/sumeds-ontologies/ontologies --offline
# The plain, unenriched ETL
meds-extract-run spec=BRATECA output_dir=$MEDS_OUTPUT_DIR skip_stages=[sumeds_enrich]
# Make a failed enrichment fail the run
meds-extract-run spec=BRATECA output_dir=$MEDS_OUTPUT_DIR "overrides=['++stage_cfg.strict=true']"
```

Enrichment never overwrites what the ETL wrote: descriptions and `parent_codes` stay, and new parents
are appended.

BRATECA records no code of a standard vocabulary (no ICD, ATC or LOINC codes, and neither NoHarm's drug
ids nor exam codes), so the rules are empty and enrichment adds nothing; `dataset.json` still records
it. The natural first rule is a `crosswalk` from the 66 exam names to LOINC, as a table hosted in
[sumeds-ontologies](https://github.com/rvandewater/sumeds-ontologies).

## Data notes

Facts about BRATECA 1.0 that the spec handles, all counted over the full release:

- **Malformed CSV records.** The release quotes a field only when it holds a double quote, so commas
    and line breaks inside two columns split their records: 4 records of `B1_Admission` (commas in
    `Discharge_Motive`, the last column) and 12 of `B1_PrescriptionItem` (4 with commas and 8 with line
    breaks in `Time`, the line breaks leaving 52 blank lines). Polars' CSV reader, which MEDS-Extract uses,
    stops at the first. The `brateca_pre_meds` pre-stage reads the two tables with Python's `csv` module,
    joins each split record back together (the commas and line breaks restored in the column), and writes
    the repaired table for `convert_to_parquet`; every other record is written unchanged. A malformed
    record that the column cannot explain stops the run instead of shifting a row's fields.
- **Date shifting.** One offset per patient, birth included (see "Subjects are patients"), so ages are
    exact: the median age at admission is 52 (the paper reports 54 for patients), and 2.5% of the
    admissions, of a cohort the paper describes as adult, are of patients younger than 18. One birth date
    falls after its admission, and one patient is admitted again after an in-hospital death.
- **Date-only discharges.** Hospital H10 (14,120 admissions) writes every discharge as a date at
    00:00:00; no other hospital has a discharge at midnight. A discharge at exactly midnight is placed at
    23:59:59 of its date, the latest time it can have happened; at midnight 1,776 of those stays would end
    before they begin. Events after the discharge (2.8% of the lab results, mostly within a week) are kept.
- **Deaths.** `MEDS_DEATH` is a discharge motive that begins with óbito (death; 14 spellings, 2,208
    admissions of 2,207 patients). Two motives of a mother's discharge that mention a fetal or newborn death are not hers.
    Deaths after discharge are not recorded.
- **Items without a name.** 47.5% of the prescription items have no `Drug_Name`, and the release does not
    include NoHarm's drug id; with nothing to name them, they are left out. Hospital H10's items also have
    no `Allergy` flag.
- **Padded names.** 5,419 exam names, 144,946 item names and 28 intervention motives carry surrounding
    whitespace, and 3,339 units are a single blank; they are stripped (a blank unit is `UNK`), so a padded
    name is the same code as the unpadded one. Discharge motives, routes and sources are never padded and
    are read as recorded.
- **Duplicates.** MEDS-Extract merges identical events, such as a drug prescribed twice on one
    prescription, or exam rows repeated at one time with one value. The release's extraction query joins
    the pharmacists' interventions to the items, so an item with several interventions is on several rows
    (42,516 items on 101,010 rows); its item event is written once.
- **Not extracted.** Free text, by default (see "Free text (opt-in)"). Also `Expiration_Date` (one day after the
    prescription in most cases), the solution-scheduling columns, and the prescription header's NoHarm
    counts of items by kind (they summarize the items, which are extracted one by one). The meaning of the
    intervention status letters (`a`, `n`, `j`, `x`, `s`, `0`) is not documented; they are kept as
    recorded.

## Free text (opt-in)

`meds-extract-run spec=BRATECA_with_text …` converts the release with the free text the default spec leaves
out. Its spec,
[`src/BRATECA_MEDS/event_configs_with_text.yaml`](src/BRATECA_MEDS/event_configs_with_text.yaml), is the
default spec plus these events, written by
[`scripts/write_opt_in_specs.py`](scripts/write_opt_in_specs.py) (run it after changing
`event_configs.yaml`; `tests/test_opt_in_specs.py` fails while it is out of date):

| Code                                         | Source                                            | Time                                   | text_value |
| -------------------------------------------- | ------------------------------------------------- | -------------------------------------- | ---------- |
| `<KIND>_NOTE//<name>`                        | `B1_PrescriptionItem.Note`                        | the prescription's `Prescription_Date` | the note   |
| `<KIND>_SCHEDULE//<name>`                    | `B1_PrescriptionItem.Time` (as typed, repaired)   | the prescription's `Prescription_Date` | the times  |
| `PHARMACIST_INTERVENTION_NOTE//<motive>`     | `B1_PrescriptionItem.(Intervention)_Note`         | `(Intervention)_Date`                  | the note   |
| `CLINICAL_NOTE//<position>` (`UNK` if blank) | `B1_ClinicalNote.Note_Text`, `Notetaker_Position` | `Note_Date`                            | the note   |

Release 1.0 ships only a demo of the clinical notes, `B1_ClinicalNote_demo.csv` ("an incomplete version of
the clinical notes", release notes of version 0.9; the full set was to follow). The `brateca_pre_meds`
pre-stage runs with `with_text: true`: it stages a full `B1_ClinicalNote.csv` if the release has one, else the
demo, as `B1_ClinicalNote`, and checks the notes' ids with the others. Texts are kept as recorded,
stripped of surrounding whitespace (the item notes' line breaks are bare carriage returns).

BRATECA documents name removal (a Bi-LSTM-CRF model, recall 0.95) and date removal for the clinical notes
only, so names may remain in any of these texts: treat the output as the credentialed release it comes
from, and do not publish excerpts of it.

## Testing

The release cannot be used in CI, so
[`tests/conftest.py`](tests/conftest.py) writes a tiny, fully synthetic input in its layout:

- [`tests/e2e_synthetic_test.py`](tests/e2e_synthetic_test.py) runs `meds-extract-run spec=BRATECA` over it without the enrichment stage and checks the output: every code family, the repaired records, patients as subjects across hospital networks, deaths and date-only discharges;
- [`tests/test_opt_in_specs.py`](tests/test_opt_in_specs.py) checks that `BRATECA_with_text` is the default
    spec plus its free text, up to date, and runs it end to end;
- [`tests/test_pre_MEDS.py`](tests/test_pre_MEDS.py) checks the pre-stage on its own, and the doctests in
    `src/` its functions;
- [`tests/test_unit_component.py`](tests/test_unit_component.py) is suMEDS's contract for codes that end in a unit;
- [`tests/test_config.py`](tests/test_config.py) checks that the spec loads and that every event describes its codes;
- [`tests/test_sumeds_rules.py`](tests/test_sumeds_rules.py) and
    [`tests/test_run_with_enrichment.py`](tests/test_run_with_enrichment.py) are suMEDS's shared contract
    tests (`sumeds.testing.contracts`, see suMEDS's
    [Testing an ETL](https://github.com/rvandewater/suMEDS/blob/main/docs/testing.md)). They check the
    rules, the post-stage order, and the enrichment against a tiny local ontology source, offline,
    including its soft failure, `suMEDS-enrich` retry and `strict`.

The [Synthetic ETL workflow](.github/workflows/synthetic-etl.yaml) also generates raw files from the
spec with [MESSY-synth](https://pypi.org/project/MESSY-synth/) and runs the ETL over them. All of these
check the spec's mechanics, not its agreement with the real release; never commit raw data or MEDS output
derived from it.

```bash
uv sync --group dev
uv run pre-commit install
uv run pytest tests/ -v
uv run pre-commit run --all-files
```

## Summary statistics

`tests/regression/full_summary_stats.json` is a
[meds_summary_stats](https://github.com/Medical-Event-Data-Standard/meds_summary_stats) fingerprint of
the MEDS dataset this ETL builds from the full release: counts, code-vocabulary digests, value and time
distributions, code-metadata coverage, splits and schema. It names no code and reports no cell of fewer
than 20 subjects and no minimum or maximum, which is what makes it safe to commit. Its diff shows what
an ETL change did to the output. Regenerate it in every pull request that changes the output, from a
build of that branch:

```bash
# Build the release with this checkout, then summarize it
scripts/summary_stats.sh full --input-dir $RAW_INPUT_DIR
# Or summarize a build of this checkout you already have
scripts/summary_stats.sh full --meds-dir $MEDS_OUTPUT_DIR
```

Both print how the statistics changed against the committed baseline before overwriting it, and refuse
a build whose enrichment failed. Add `--compare` to check a build without writing anything; it exits 1
when [`tests/regression/policy.yaml`](tests/regression/policy.yaml) flags an error. The
[Summary stats workflow](.github/workflows/summary-stats.yaml) warns when a pull request changes `src/`
without regenerating the baseline.

## Releasing

Set up a [PyPI trusted publisher](https://docs.pypi.org/trusted-publishers/) for this repository (see
[the template's instructions](https://github.com/Medical-Event-Data-Standard/ETL_MEDS_Template#pypi)),
then push a version tag (e.g. `git tag 0.1.0 && git push origin 0.1.0`): the release workflow builds,
publishes to PyPI and creates a signed GitHub release. Zenodo archives each
GitHub release ([`.zenodo.json`](.zenodo.json) holds its metadata); see [Citation](#citation).

This repository was generated from the
[ETL_MEDS_Template](https://github.com/Medical-Event-Data-Standard/ETL_MEDS_Template) copier template;
run `uvx copier update` (with a clean git tree) to pull in template improvements.

## Breaking changes

Each release that changes the output (codes, columns, values) gets an entry here, newest first: what
changed, from which version, and how to migrate (an old → new code mapping or regex).

None yet.

## Citation

If you use this ETL, cite this software and the dataset you built with it.

**This ETL.** Every GitHub release of this repository is archived on [Zenodo](https://zenodo.org/); the DOI
[10.5281/zenodo.25602525](https://doi.org/10.5281/zenodo.25602525) covers all versions and always resolves to the
latest one. GitHub's *Cite this repository* button reads [`CITATION.cff`](CITATION.cff).

```bibtex
@software{vandewater2026bratecameds,
  author = {van de Water, Robin},
  title = {{BRATECA-MEDS}: a {MEDS-Extract} {ETL} for the {Brazilian} {Tertiary} {Care} {Dataset}},
  year = {2026},
  publisher = {Zenodo},
  doi = {10.5281/zenodo.25602525},
  url = {https://doi.org/10.5281/zenodo.25602525}
}
```

**BRATECA**, as its [PhysioNet page](https://physionet.org/content/brateca/1.0/) asks: the dataset, its paper and
PhysioNet's standard citation.

- Dias, H., & Ulbrich, A. H. D. P. d. (2022). BRATECA (Brazilian Tertiary Care Dataset): a Clinical Information Dataset for the Portuguese Language (version 1.0). PhysioNet. RRID:SCR_007345. <https://doi.org/10.13026/cmab-j041>
- Consoli, B., dos Santos, H. D. P., Ulbrich, A. H. D. P. S., Vieira, R., & Bordini, R. H. (2022). BRATECA (Brazilian Tertiary Care Dataset): a Clinical Information Dataset for the Portuguese Language. In Proceedings of the Thirteenth Language Resources and Evaluation Conference (LREC 2022), 5609–5616. <https://aclanthology.org/2022.lrec-1.602/>
- Pollard, T., Moody, B. E., Lehman, L., Gow, B., Fernandes, C., Xie, C., Johnson, A., Mark, R. G., & Heldt, T. (2026). PhysioNet as a global platform for biomedical research. Nature Health, 1(8), 792–795. <https://doi.org/10.1038/s44360-026-00096-z>

```bibtex
@misc{dias2022brateca,
  author = {Dias, Henrique and Ulbrich, Ana Helena Dias Pereira dos},
  title = {{BRATECA} ({Brazilian} {Tertiary} {Care} {Dataset}): a Clinical Information Dataset for the {Portuguese} Language},
  howpublished = {PhysioNet},
  note = {Version 1.0. RRID:SCR\_007345},
  year = {2022},
  doi = {10.13026/cmab-j041},
  url = {https://doi.org/10.13026/cmab-j041}
}

@inproceedings{consoli-etal-2022-brateca,
  title = {{BRATECA} ({B}razilian Tertiary Care Dataset): a Clinical Information Dataset for the {P}ortuguese Language},
  author = {Consoli, Bernardo and dos Santos, Henrique D. P. and Ulbrich, Ana Helena D. P. S. and Vieira, Renata and Bordini, Rafael H.},
  booktitle = {Proceedings of the Thirteenth Language Resources and Evaluation Conference},
  month = jun,
  year = {2022},
  address = {Marseille, France},
  publisher = {European Language Resources Association},
  url = {https://aclanthology.org/2022.lrec-1.602/},
  pages = {5609--5616}
}

@article{pollard2026physionet,
  author = {Pollard, Tom and Moody, Benjamin and Lehman, Li-wei and Gow, Brian and Fernandes, Chrystinne and Xie, Chen and Johnson, Alistair and Mark, Roger and Heldt, Thomas},
  title = {{PhysioNet} as a global platform for biomedical research},
  journal = {Nature Health},
  volume = {1},
  number = {8},
  pages = {792--795},
  year = {2026},
  doi = {10.1038/s44360-026-00096-z}
}
```
