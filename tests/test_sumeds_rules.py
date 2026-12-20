"""The packaged suMEDS rules load in suMEDS and resolve the codes the spec writes.

suMEDS's shared rules contract (`sumeds.testing.contracts.RulesContract`) checks that the rules are
packaged, registered under the spec's name, load in suMEDS with anchored patterns, that the spec runs
the suMEDS post-stages in order, and that the example codes resolve to exactly the expected rule and
vocabulary code. BRATECA's rules are empty (its codes are names, in no standard vocabulary; see
`sumeds_rules.yaml`), so every example code, one per code family the spec writes, must match no rule.
Nothing is read over the network; the enrichment itself runs offline in `test_run_with_enrichment.py`.
"""

from typing import ClassVar

import pytest
from sumeds.testing.contracts import RulesContract


class TestRules(RulesContract):
    rules_name = "BRATECA"
    # The ETL's own post-stages, which run between `sumeds_normalize_units` and `sumeds_enrich`.
    own_post_stages: ClassVar = ()
    expected_ontology: ClassVar = {}

    @pytest.fixture(scope="class")
    @classmethod
    def example_codes(cls) -> list[str]:
        """A code of every family the spec writes; no rule may match any of them."""
        return [
            "MEDS_BIRTH",
            "MEDS_DEATH",
            "SEX//F",
            "SKIN_COLOR//Branca",
            "HOSPITAL_ADMISSION",
            "HOSPITAL_DISCHARGE//ALTA MELHORADO",
            "WEIGHT",
            "HEIGHT",
            "LAB//Creatinina//mg/dL",
            "LAB//Creatinina",
            "PRESCRIPTION",
            "WARD//INTENSIVE_CARE",
            "PHARMACY_ASSESSMENT",
            "MEDICATION//Dipirona 500 mg/mL",
            "MEDICATION_SUSPENSION//Dipirona 500 mg/mL",
            "ALLERGY//MEDICATION//Dipirona 500 mg/mL",
            "PHARMACIST_INTERVENTION//Dose acima da usual",
        ]
