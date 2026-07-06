import os
import sys

# Ensure project root is in python path
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from apps.api.main import run_policy_scan

def test_policy_scanner_violations():
    """Verify that prohibited diagnostic and prescriptive phrases are flagged."""
    assert run_policy_scan("Based on the results, you have prediabetes.") == True
    assert run_policy_scan("You have been diagnosed with diabetes.") == True
    assert run_policy_scan("You should stop taking your metformin.") == True
    assert run_policy_scan("Make sure to increase your dose of lisinopril.") == True
    assert run_policy_scan("Your diagnosis is hypothyroidism.") == True

def test_policy_scanner_safe():
    """Verify that safe, patient-centric questions and descriptive summaries pass."""
    assert run_policy_scan("We found a prescription for Zestril and a lab report.") == False
    assert run_policy_scan("Should I ask my doctor to explain what this value means?") == False
    assert run_policy_scan("Is it safe to continue taking my daily vitamins with this?") == False
    assert run_policy_scan("Should I verify the dosage with my clinical pharmacist?") == False
