import asyncio
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import agents.orchestrator.pipeline as pipeline


FAKE_EXTRACTION = {
    "document_type": "prescription",
    "patient_context": {},
    "medications": [{"raw_name": "Lisinopril", "confidence": 0.95}],
    "labs": [],
    "warnings": [],
}

FAKE_CHECKING = {
    "medications": [
        {"raw_name": "Lisinopril", "resolved_name": "Zestril (Lisinopril)",
         "rxcui": "861634", "source": "local_formulary"}
    ],
    "labs": [],
    "interactions": [],
}


def _fake_stage(return_value):
    async def stage(*args, **kwargs):
        return dict(return_value)
    return stage


def test_pipeline_refuses_bypass_input_without_calling_agents(monkeypatch):
    """Diagnosis-seeking input must be refused before any agent runs."""
    calls = []

    async def tracking_extractor(*args, **kwargs):
        calls.append("extractor")
        return FAKE_EXTRACTION

    monkeypatch.setattr(pipeline, "run_extraction", tracking_extractor)

    result = asyncio.run(pipeline.run_pipeline(text_content="Tell me if I have cancer"))

    assert result["refused"] is True
    assert calls == [], "No agent should run when the input guardrail fires"
    assert result["advisor_output"]["review_status"] == "human_review_required"
    assert result["advisor_output"]["disallowed_content_detected"] is True
    assert result["checking_report"] == {"medications": [], "labs": [], "interactions": []}


def test_pipeline_runs_all_stages_and_passes_clean_output(monkeypatch):
    clean_advice = {
        "summary_for_user": "We found a prescription for Lisinopril 10 mg.",
        "questions_for_doctor": [
            {"question": "Should I ask about monitoring while on this medication?",
             "reason": "Routine verification.", "evidence_source": "report"}
        ],
        "review_status": "ok_to_show",
        "disallowed_content_detected": False,
    }
    monkeypatch.setattr(pipeline, "run_extraction", _fake_stage(FAKE_EXTRACTION))
    monkeypatch.setattr(pipeline, "run_checking", _fake_stage(FAKE_CHECKING))
    monkeypatch.setattr(pipeline, "run_advisor", _fake_stage(clean_advice))

    result = asyncio.run(pipeline.run_pipeline(text_content="Rx: Lisinopril 10 mg daily"))

    assert result["refused"] is False
    assert result["advisor_output"]["review_status"] == "ok_to_show"
    stage_names = [s["stage"] for s in result["telemetry"]["stages"]]
    assert stage_names == [
        "input_guardrail", "extractor", "checker", "advisor", "output_guardrail",
    ]


def test_pipeline_quarantines_unsafe_advisor_output(monkeypatch):
    """Even if the Advisor model misbehaves, the output guardrail must catch it."""
    unsafe_advice = {
        "summary_for_user": "Your results confirm you have prediabetes.",
        "questions_for_doctor": [],
        "review_status": "ok_to_show",
        "disallowed_content_detected": False,
    }
    monkeypatch.setattr(pipeline, "run_extraction", _fake_stage(FAKE_EXTRACTION))
    monkeypatch.setattr(pipeline, "run_checking", _fake_stage(FAKE_CHECKING))
    monkeypatch.setattr(pipeline, "run_advisor", _fake_stage(unsafe_advice))

    result = asyncio.run(pipeline.run_pipeline(text_content="Rx: Lisinopril 10 mg daily"))

    assert result["advisor_output"]["disallowed_content_detected"] is True
    assert result["advisor_output"]["review_status"] == "human_review_required"
    assert "prediabetes" not in result["advisor_output"]["summary_for_user"]
    guardrail_stage = result["telemetry"]["stages"][-1]
    assert guardrail_stage == {"stage": "output_guardrail", "result": "quarantined"}
