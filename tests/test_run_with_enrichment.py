"""`meds-extract-run spec=BRATECA` runs the ETL and then suMEDS enrichment, offline.

The tests are suMEDS's shared enrichment contract (`sumeds.testing.contracts.EnrichmentContract`), run
over the synthetic input of `e2e_synthetic_test.py`: once with `skip_stages=[sumeds_enrich]` (the plain
ETL) and once with the stage, against an empty ontology source in suMEDS's `sumeds-ontologies/0.1`
layout, so nothing is read over the network. Further runs check the soft failure without packs, its
`suMEDS-enrich` retry, `strict` and `offline`. BRATECA's rules are empty, so the enrichment must leave
every code as the ETL wrote it.
"""

from typing import ClassVar

from sumeds.testing.contracts import EnrichmentContract


class TestEnrichment(EnrichmentContract):
    rules_name = "BRATECA"
    unenriched_codes: ClassVar = [
        "MEDS_BIRTH",
        "HOSPITAL_DISCHARGE//ALTA MELHORADO",
        "LAB//Creatinina//mg/dL",
        "LAB//Creatinina",
        "MEDICATION//Dipirona 500 mg/mL",
        "PHARMACIST_INTERVENTION//Dose acima da usual",
    ]
