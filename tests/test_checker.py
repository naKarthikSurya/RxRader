import asyncio
import os
import sys

# Ensure project root is in python path
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from mcp_server.medical_reference_server.server import (
    resolve_drug_name,
    check_demo_interactions,
    normalize_lab_name,
    validate_lab_observation
)

def test_resolve_drug_name_local():
    """Verify that a drug in our local formulary is resolved successfully."""
    result = asyncio.run(resolve_drug_name("Lisinopril"))
    
    assert "candidates" in result
    assert len(result["candidates"]) > 0
    
    cand = result["candidates"][0]
    assert cand["rxcui"] == "861634"
    assert "Lisinopril" in cand["name"]

def test_check_demo_interactions():
    """Verify that interaction warnings are triggered for known pairs."""
    # Zestril/Lisinopril (861634) and Potassium Chloride (3262)
    result = check_demo_interactions(["861634", "3262"])
    
    assert "flags" in result
    assert len(result["flags"]) == 1
    
    flag = result["flags"][0]
    assert flag["severity"] == "High"
    assert "Potassium" in flag["description"]

def test_normalize_lab_name():
    """Verify lab name normalization matching aliases."""
    result = normalize_lab_name("HbA1c test")
    
    assert result["status"] == "recognized"
    assert result["loinc"] == "4548-4"
    assert result["canonical_name"] == "Hemoglobin A1c"

def test_validate_lab_observation_out_of_range():
    """Verify that lab value checks identify out-of-range values."""
    # HbA1c standard normal range upper limit is 5.7
    result = validate_lab_observation(
        test_loinc="4548-4",
        value=6.5,
        unit="%"
    )
    
    assert result["status"] == "high"
    assert "high" in result["message"].lower()

def test_validate_lab_observation_normal():
    """Verify that lab value checks identify normal values."""
    result = validate_lab_observation(
        test_loinc="83112-3", # TSH
        value=2.0,
        unit="uIU/mL"
    )
    
    assert result["status"] == "normal"
