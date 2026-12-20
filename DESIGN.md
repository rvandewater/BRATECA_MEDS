# Design choices

Why BRATECA_MEDS maps the release the way it does. The README says _what_ the output is; this file records the
reasons, the alternatives that were tried and replaced, and the points still open. The repository's history was
restarted when it was published, so this file is the record of how the design came about.

## Scope

- **Release.** The ETL targets BRATECA v1.0, the version it was built and checked on. The only release note of
    v1.1 is an access change (contributor review); its pages describe the same tables and methods, but its files
    were not compared with v1.0's.
- **One file.** The mapping is a single MESSY spec (`src/BRATECA_MEDS/event_configs.yaml`) run by MEDS-Extract's
    `meds-extract-run`. Code is written only for what MESSY cannot express (the pre-stage below).

## Subjects

**A subject is a patient: `10 * Patient_ID + network`.** The network is the group of hospitals that number their
patients alike: 1 for H1 to H7, 2 for H8, 3 for H9 and 4 for H10 (`NETWORK` in `pre_MEDS.py`, mirrored in the
spec's `_defaults.subject_id`).

- _Why a patient._ The release's date anonymizer (`B1 Date Anonymizer.ipynb` in
    [noharm-ai/brateca](https://github.com/noharm-ai/brateca)) shifts every date, birth included, by one offset
    per `Patient_ID`. The data agrees: every patient's admissions fall within 271 days of each other, the
    extraction window. A patient's admissions are therefore one timeline, and ages are exact.
- _Why the network._ A `Patient_ID` shared by two of H1 to H7 has the same birth date for 98-100% of the ids
    each pair shares. One that H9 or H10 shares with any other hospital never has the same birth date. H8 shares
    none. Keying on `Patient_ID` alone would merge different people. Keyed by network there are 52,995 patients,
    close to the paper's 52,973.
- _Why an arithmetic id._ MEDS needs an integer subject, and the spec computes it on every row from that row's
    own columns, with no lookup table. Every row of an admission is at a hospital of its network, including the
    39,590 prescriptions written at another hospital. So all the events of an admission get the same subject.
- _Replaced design._ The first version made each **admission** a subject and wrote its own patient-grouped
    splits. It followed the paper (Consoli et al. 2022, section 4.2), which says each admission was shifted on its
    own and that a patient's admissions keep no temporal relation. The anonymizer code and the data contradict
    that, so the patient subject replaced it before the first public version.
- _Splits._ MEDS-Extract's own seeded 80/10/10 split of subjects. Because a subject is a patient, all of a
    patient's admissions are in one split. No custom splits file is needed.
- _Admission._ Every event except `MEDS_BIRTH`, `SEX` and `SKIN_COLOR` carries `admission_id`, so stays can be
    rebuilt. `admission_id` and `prescription_id` are `raw_source_id_columns`, and `hospital_id` is a
    `site_id_columns` entry.
- _Static demographics._ Birth date, sex and skin color are recorded on each admission. A patient's identical
    rows collapse into one event. The few patients whose admissions disagree (26 birth dates, 29 sexes, 304 skin
    colors in v1.0) get every recorded value; the ETL does not pick one.

## The pre-stage `brateca_pre_meds`

It is the only code in the package. It runs before the canonical stages and writes into its own output
directory, never into the raw release.

- **CSV repair.** The release quotes a field only when it holds a double quote, so commas and line breaks
    inside `B1_Admission.Discharge_Motive` and `B1_PrescriptionItem.Time` split 16 records. Polars, which
    MEDS-Extract uses, stops at the first of them, and a lenient reader would shift fields silently. The stage
    rejoins each split record from the one column that explains it. If a malformed record has no such column, it
    stops the run rather than guess.
- **Id checks.** The run stops if a row names a hospital that `NETWORK` does not list, because its patients
    would silently join network 1. It also stops if an admission's rows name two patients, because its events
    would then split between subjects. A future release with a new hospital therefore fails loudly instead of
    merging patients. `check_ids: false` downgrades both checks to log messages. It exists only for MESSY-synth's
    synthetic data, whose ids are made up table by table (the synthetic-etl workflow).
- **Notes staging.** With `with_text`, it stages the clinical notes under the name the opt-in spec reads: the
    full file if a release has one, else the v1.0 demo.

## Time

- **Timestamps as released.** Times are the shifted calendar timestamps. Nothing is re-based to the admission.
- **Date-only discharges.** Hospital H10 writes every discharge as a date at 00:00:00; no other hospital has a
    discharge at midnight. A midnight discharge is placed at 23:59:59 of its date, the latest time it can have
    happened, as OMOP-MEDS places events that have no time of day. At midnight, 1,776 stays would end before
    they begin.
- **Weight and height** have no measurement time in v1.0, so they sit at the admission. A weight of 0 is
    dropped.
- **Prescription items** have no administration record and no time of their own. They are timed at their
    prescription's `Prescription_Date` and mean "prescribed then", not "given then". Suspensions and pharmacist
    interventions use their own dates.
- **Pharmacy assessment** is an event only when `Pharmacy_Assessment` is `s`. Unreviewed prescriptions also carry
    an `Assessment_Date`, which is not a review.
- **Events outside the stay** (2.8% of lab results, after discharge) are kept. The release gives no reason to
    drop them.

## Codes and values

- **Source vocabulary, as recorded.** Exam, drug, route and discharge-motive names stay in Portuguese, in each
    hospital's spelling. No standard code is claimed where the release gives none.
- **Labs: `LAB//<exam>//<unit>`.** The unit is part of the code because 13 of the 66 exams are recorded in more
    than one unit. A missing or blank unit is `UNK`. `sumeds_link_unit_siblings` (with `link_single_units`) gives
    each code its unit-less stem as a parent. Descriptions put the unit in brackets so that the stem gets a
    unit-free description. `sumeds_normalize_units` writes UCUM and keeps the spelling as recorded.
- **Stripping.** Exam names, item names and intervention motives are stripped of surrounding whitespace, so a
    padded name is the same code as the unpadded one. dftly has no strip function, so the spec extracts from the
    first to the last non-space character. It uses `[\s\S]` rather than an inline `(?s)` flag, which MESSY-synth
    cannot generate data for.
- **Item kinds.** `Source` becomes `MEDICATION`, `SOLUTION`, `PROCEDURE` or `DIET`. Two hospitals spell diets
    differently (`Dieta`, `Dietas`).
- **Death.** `MEDS_DEATH` is written when a discharge motive begins with óbito, in any of its 14 spellings. Motives
    of a mother's discharge that mention a fetal or newborn death are excluded. Deaths after discharge are not in
    the release, so a patient without `MEDS_DEATH` is not known to be alive.
- **Values kept on events.** The prescription's NoHarm outlier score is its numeric value. Items carry
    `Normalized_Dosage` as their value, with `dose`, `daily_frequency` and `route` as extra columns.
    Interventions keep their undocumented status letter as `text_value` and their error and cost flags as
    booleans.
- **No enrichment rules.** The release has no ICD, ATC, LOINC or NoHarm drug id, so `sumeds_rules.yaml` is
    empty. The enrichment stage still runs and records that in `dataset.json`.

## Left out

- **Items without a name.** 47.5% of items have no `Drug_Name`, and the release has no drug id, so nothing could
    name them.
- **Summary columns.** These are the prescription header's NoHarm counts of items by kind, which duplicate the
    items extracted one by one, and `Expiration_Date`.
- **Solution columns.** These are the scheduling columns of solutions.
- **Free text, by default.** Item notes, typed administration times, intervention notes and clinical notes are
    left out of the default spec. BRATECA documents name removal for the clinical notes only, so the default
    output carries no text that could hold names. The opt-in spec `BRATECA_with_text` adds them as `text_value`.
    `scripts/write_opt_in_specs.py` writes it from the default spec plus its own blocks, so the two cannot drift
    apart (a test checks this). Its output should be handled as the credentialed release it comes from.

## Verification

- **Synthetic tests.** `tests/conftest.py` writes a tiny made-up release in the real layout and CSV dialect,
    including the malformed records. It covers every hospital network, a prescription written at another hospital
    of the network, and one `Patient_ID` that belongs to two people. The end-to-end tests run the registered
    specs over it.
- **MESSY-synth.** The synthetic-etl workflow generates data from the spec itself and runs the ETL on it. That
    catches expressions that only work on one release's dtypes.
- **Real data, aggregate only.** BRATECA is credentialed. Every check on the real release used scripts that
    print only counts, shares and quantiles, never rows or values. No derived data is kept.
- **Summary statistics.** `tests/regression/full_summary_stats.json` is a meds_summary_stats fingerprint of the
    full build. It names no code and reports no cell under 20 subjects, so it can be committed. Every change to
    the output regenerates it, and its diff shows what changed.

## Open points

- **LOINC crosswalk.** A crosswalk from the 66 exam names, as a table in
    [sumeds-ontologies](https://github.com/rvandewater/sumeds-ontologies), would be the first useful enrichment
    rule. It would publish the release's list of exam names, so it waits for a decision on that.
- **Undocumented release details.** These are open questions to the dataset's maintainers:
    - the exact window, and whether a stay's discharge had to fall in it (the published SQL filters on admission
        and prescription dates);
    - what the extraction's `agregada` and `concilia` filters exclude;
    - the meaning of the intervention status letters;
    - the units of `Dosage`, `Normalized_Dosage`, weight and height (read as kg and cm from their ranges);
    - why v1.0 holds 72,085 admissions where the paper reports 73,040.
- **v1.1 files.** They have not been compared with v1.0's.
