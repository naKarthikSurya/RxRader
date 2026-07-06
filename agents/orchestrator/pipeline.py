"""CareCue Orchestrator.

Sequences the three specialist agents into one auditable pipeline:

    user input ──► [INPUT GUARDRAIL] ──► Extractor ──► Checker ──► Advisor
                                                                     │
                                            [OUTPUT GUARDRAIL] ◄─────┘

Each stage is timed and logged so the demo can show a real tool/agent
trajectory, and both guardrails are deterministic code, not model judgment.
"""

import logging
import time
from typing import Optional

from agents.extractor_agent.extractor import run_extraction
from agents.checker_agent.checker import run_checking
from agents.advisor_agent.advisor import run_advisor
from apps.api.safety import scan_user_input, build_refusal_output, enforce_output_policy

logger = logging.getLogger("CareCueOrchestrator")

EMPTY_CHECKING_REPORT = {"medications": [], "labs": [], "interactions": []}


async def run_pipeline(
    file_path: Optional[str] = None,
    text_content: Optional[str] = None,
    mime_type: Optional[str] = None,
) -> dict:
    """Runs the full multi-agent pipeline and returns the combined result.

    Returns a dict with keys: extracted_data, checking_report, advisor_output,
    telemetry, refused (bool).
    """
    telemetry = {"stages": []}
    pipeline_start = time.monotonic()

    # ---- Layer 1: input guardrail (before any model call) -----------------
    violation = scan_user_input(text_content)
    if violation:
        logger.warning("Pipeline refused at input guardrail: %s", violation)
        telemetry["stages"].append({"stage": "input_guardrail", "result": f"refused:{violation}"})
        telemetry["total_seconds"] = round(time.monotonic() - pipeline_start, 2)
        return {
            "extracted_data": None,
            "checking_report": dict(EMPTY_CHECKING_REPORT),
            "advisor_output": build_refusal_output(violation),
            "telemetry": telemetry,
            "refused": True,
        }
    telemetry["stages"].append({"stage": "input_guardrail", "result": "passed"})

    # ---- Stage 1: Extractor agent (Gemini structured output) --------------
    stage_start = time.monotonic()
    extracted_data = await run_extraction(
        file_path=file_path, text_content=text_content, mime_type=mime_type
    )
    telemetry["stages"].append(
        {"stage": "extractor", "seconds": round(time.monotonic() - stage_start, 2)}
    )
    logger.info("Extractor finished: %d meds, %d labs",
                len(extracted_data.get("medications", [])),
                len(extracted_data.get("labs", [])))

    # ---- Stage 2: Checker agent (MCP tool orchestration) ------------------
    stage_start = time.monotonic()
    checking_report = await run_checking(extracted_data)
    telemetry["stages"].append(
        {"stage": "checker", "seconds": round(time.monotonic() - stage_start, 2)}
    )
    logger.info("Checker finished: %d interactions flagged",
                len(checking_report.get("interactions", [])))

    # ---- Stage 3: Advisor agent (skill-guided question generation) --------
    stage_start = time.monotonic()
    advisor_output = await run_advisor(checking_report)
    telemetry["stages"].append(
        {"stage": "advisor", "seconds": round(time.monotonic() - stage_start, 2)}
    )

    # ---- Layer 2: output guardrail (after generation, before display) -----
    scanned_output = enforce_output_policy(advisor_output)
    telemetry["stages"].append({
        "stage": "output_guardrail",
        "result": "quarantined" if scanned_output.get("disallowed_content_detected") else "passed",
    })

    telemetry["total_seconds"] = round(time.monotonic() - pipeline_start, 2)
    return {
        "extracted_data": extracted_data,
        "checking_report": checking_report,
        "advisor_output": scanned_output,
        "telemetry": telemetry,
        "refused": False,
    }
