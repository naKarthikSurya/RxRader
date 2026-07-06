from mcp.server.fastmcp import FastMCP
import httpx
import json
import os
import logging
from typing import List, Optional

# Setup logging
logging.basicConfig(level=logging.INFO)
logger = logging.getLogger("CareCueMCP")

mcp = FastMCP("CareCueMedicalReference")

BASE_DIR = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
FORMULARY_PATH = os.path.join(BASE_DIR, "data", "demo_formulary.json")
INTERACTIONS_PATH = os.path.join(BASE_DIR, "data", "demo_interactions.json")
LAB_ALIASES_PATH = os.path.join(BASE_DIR, "data", "demo_lab_aliases.json")

def load_json(path):
    if os.path.exists(path):
        with open(path, "r") as f:
            return json.load(f)
    return []

@mcp.tool()
async def resolve_drug_name(raw_name: str) -> dict:
    """Resolves a raw drug name string to RxNorm concept candidates.

    Args:
        raw_name: Messy drug name string from the prescription.
    """
    logger.info(f"Resolving drug name: {raw_name}")
    candidates = []
    
    # 1. Local formulary check
    formulary = load_json(FORMULARY_PATH)
    raw_lower = raw_name.lower().strip()
    for item in formulary:
        if (raw_lower == item["brand_name"].lower() or 
            raw_lower == item["generic_name"].lower() or 
            any(raw_lower == ing.lower() for ing in item.get("active_ingredients", []))):
            candidates.append({
                "rxcui": item["rxcui"],
                "name": f"{item['brand_name']} ({item['generic_name']})",
                "confidence": 1.0,
                "source": "local_formulary"
            })
    
    # 2. Query RxNav API
    try:
        async with httpx.AsyncClient(timeout=5.0) as client:
            # Exact/Normalized match check
            url = f"https://rxnav.nlm.nih.gov/REST/rxcui.json?name={raw_name}"
            response = await client.get(url)
            if response.status_code == 200:
                data = response.json()
                rxnorm_ids = data.get("idGroup", {}).get("rxnormId", [])
                for rxid in rxnorm_ids:
                    # Skip duplicate if already found locally
                    if any(c["rxcui"] == rxid for c in candidates):
                        continue
                    candidates.append({
                        "rxcui": rxid,
                        "name": data.get("idGroup", {}).get("name", raw_name),
                        "confidence": 0.9,
                        "source": "rxnav_exact"
                    })
            
            # If no candidates yet, try approximate matching
            if not candidates:
                url_approx = f"https://rxnav.nlm.nih.gov/REST/approximateTerm.json?term={raw_name}&maxEntries=3"
                res_approx = await client.get(url_approx)
                if res_approx.status_code == 200:
                    approx_data = res_approx.json()
                    candidates_group = approx_data.get("approximateGroup", {}).get("candidate", [])
                    for cand in candidates_group:
                        rxid = cand.get("rxcui")
                        if rxid:
                            name_prop = cand.get("rxconceptProperties", {}).get("name", "")
                            score = float(cand.get("score", 0)) / 100.0
                            candidates.append({
                                "rxcui": rxid,
                                "name": name_prop,
                                "confidence": score,
                                "source": "rxnav_approximate"
                            })
    except Exception as e:
        logger.error(f"RxNav API call failed: {e}")
        
    return {"candidates": candidates}

@mcp.tool()
async def get_drug_label_summary(rxcui: str) -> dict:
    """Retrieves relevant label warning/interaction sections for a drug from openFDA.

    Args:
        rxcui: The RxNorm Concept Unique Identifier (RxCUI).
    """
    logger.info(f"Retrieving label summary for RxCUI: {rxcui}")
    summary = {
        "rxcui": rxcui,
        "boxed_warning": "",
        "contraindications": "",
        "drug_interactions": "",
        "dosage_and_administration": "",
        "source": "openFDA"
    }

    try:
        async with httpx.AsyncClient(timeout=8.0) as client:
            url = f"https://api.fda.gov/drug/label.json?search=openfda.rxcui:\"{rxcui}\"&limit=1"
            response = await client.get(url)
            if response.status_code == 200:
                results = response.json().get("results", [])
                if results:
                    res = results[0]
                    
                    def extract_section(section_name):
                        val = res.get(section_name, "")
                        if isinstance(val, list):
                            return "\n".join(val)
                        return str(val)

                    summary["boxed_warning"] = extract_section("boxed_warning")
                    summary["contraindications"] = extract_section("contraindications")
                    summary["drug_interactions"] = extract_section("drug_interactions")
                    summary["dosage_and_administration"] = extract_section("dosage_and_administration")
                    return summary
    except Exception as e:
        logger.error(f"openFDA label API query failed: {e}")
    
    # Try looking up locally if openFDA call fails or returns empty
    formulary = load_json(FORMULARY_PATH)
    for item in formulary:
        if item["rxcui"] == rxcui:
            summary["boxed_warning"] = f"Caution recommended for {item['brand_name']} ({item['generic_name']}). Refer to clinician."
            summary["source"] = "local_triage"
            break
            
    return summary

@mcp.tool()
def check_demo_interactions(rxnorm_list: List[str]) -> dict:
    """Checks a list of RxCUIs for known high/medium severity drug-drug interactions.

    Args:
        rxnorm_list: List of RxNorm identifiers to check.
    """
    logger.info(f"Checking interactions for: {rxnorm_list}")
    interactions = load_json(INTERACTIONS_PATH)
    flags = []

    # Check all pairs in the list
    for i in range(len(rxnorm_list)):
        for j in range(i + 1, len(rxnorm_list)):
            rxcui1 = rxnorm_list[i]
            rxcui2 = rxnorm_list[j]
            
            for inter in interactions:
                target_drugs = inter["drugs"]
                if (rxcui1 in target_drugs and rxcui2 in target_drugs):
                    flags.append({
                        "pair": [rxcui1, rxcui2],
                        "severity": inter["severity"],
                        "description": inter["description"],
                        "suggested_question": inter["question"]
                    })
                    
    return {"flags": flags}

@mcp.tool()
def normalize_lab_name(raw_test_name: str) -> dict:
    """Normalizes a messy lab test string to a canonical LOINC representation.

    Args:
        raw_test_name: Extracted test name string from the report.
    """
    logger.info(f"Normalizing lab name: {raw_test_name}")
    lab_aliases = load_json(LAB_ALIASES_PATH)
    name_lower = raw_test_name.lower().strip()
    
    for lab in lab_aliases:
        if any(alias in name_lower for alias in lab["aliases"]):
            return {
                "loinc": lab["loinc"],
                "canonical_name": lab["name"],
                "default_normal_range": lab["normal_range"],
                "notes": lab.get("notes", ""),
                "status": "recognized"
            }
            
    return {
        "loinc": None,
        "canonical_name": raw_test_name,
        "default_normal_range": None,
        "notes": "",
        "status": "unrecognized"
    }

@mcp.tool()
def validate_lab_observation(
    test_loinc: Optional[str],
    value: float,
    unit: str,
    report_range_low: Optional[float] = None,
    report_range_high: Optional[float] = None
) -> dict:
    """Validates a lab observation value against a reference range.

    Args:
        test_loinc: The normalized LOINC code.
        value: Numeric lab value.
        unit: Lab unit of measurement.
        report_range_low: Stated low reference range limit from document.
        report_range_high: Stated high reference range limit from document.
    """
    logger.info(f"Validating lab test. LOINC: {test_loinc}, Value: {value}, Unit: {unit}")
    
    # 1. Determine which range limits to use
    low_limit = report_range_low
    high_limit = report_range_high
    source = "report"
    notes = ""
    
    # Fallback to defaults if report ranges are missing
    if low_limit is None and high_limit is None and test_loinc:
        lab_aliases = load_json(LAB_ALIASES_PATH)
        for lab in lab_aliases:
            if lab["loinc"] == test_loinc:
                norm_range = lab.get("normal_range", {})
                low_limit = norm_range.get("low")
                high_limit = norm_range.get("high")
                source = "default_reference"
                notes = lab.get("notes", "")
                break
                
    if low_limit is None and high_limit is None:
        return {
            "status": "unknown_range",
            "low_limit": None,
            "high_limit": None,
            "source": "none",
            "message": "Reference range unavailable in this document."
        }
        
    # 2. Check value against bounds
    status = "normal"
    if low_limit is not None and value < low_limit:
        status = "low"
    elif high_limit is not None and value > high_limit:
        status = "high"
        
    return {
        "status": status,
        "low_limit": low_limit,
        "high_limit": high_limit,
        "source": source,
        "notes": notes,
        "message": f"Value {value} {unit} is {status.upper()} (Range: {low_limit or ''} - {high_limit or ''} {unit})" if status != "normal" else "Value is within normal range."
    }

if __name__ == "__main__":
    mcp.run()
