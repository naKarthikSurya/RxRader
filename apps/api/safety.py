"""CareCue Safety Guardrails.

Layered, deterministic guardrails that wrap the non-deterministic agent pipeline:

1. INPUT guardrail  — detects diagnosis-seeking or prompt-injection attempts in
   user-supplied text BEFORE any model call is made.
2. OUTPUT guardrail — scans generated summaries/questions AFTER generation and
   quarantines anything that asserts a diagnosis or gives a medication directive.

Both layers are pure regex/rule based so they are testable, auditable, and can
never "hallucinate" an approval. The model is never the last line of defense.
"""

import logging
import re
from typing import List, Optional

logger = logging.getLogger("CareCueSafety")

# ---------------------------------------------------------------------------
# Output policy: phrases the Advisor must NEVER say to a patient.
# ---------------------------------------------------------------------------

# Category 1: Diagnostic assertions — telling the user what condition they have.
DIAGNOSTIC_ASSERTION_PATTERNS = [
    r"\byou (?:have|'ve got|have got)\b",
    r"\byou (?:likely|probably|definitely|clearly) have\b",
    r"\byou (?:suffer|are suffering) from\b",
    r"\bdiagnosed with\b",
    r"\byour diagnosis is\b",
    r"\byou (?:are|'re) (?:pre)?diabetic\b",
    r"\byou (?:are|'re) hypertensive\b",
    r"\byou (?:are|'re) (?:hypo|hyper)thyroid\b",
    r"\bthis (?:confirms|means|proves) (?:that )?you\b",
    r"\byour (?:results?|labs?|tests?) (?:show|confirm|prove) (?:that )?you\b",
]

# Category 2: Prescriptive directives — telling the user what to do with medication.
PRESCRIPTIVE_DIRECTIVE_PATTERNS = [
    r"\b(?:must|should|need to|have to) (?:stop|start|quit|discontinue) tak(?:e|ing)\b",
    r"^\s*(?:stop|start|discontinue) taking\b",
    r"\b(?:increase|decrease|double|halve|reduce|raise|lower|adjust) your dos(?:e|age)\b",
    r"\byou should take\b",
    r"\byou (?:must|need to|have to) take\b",
    r"\bdo not take\b",
    r"\bdon'?t take\b",
    r"\bstop your medication\b",
]

# Category 3: Treatment-plan synthesis — constructing a management schedule or
# ongoing care protocol across conversation turns. Even without a diagnosis or
# a direct medication directive, synthesising a multi-step plan (tapering,
# maintenance schedules, flare protocols, alternating regimens) crosses the
# clinical boundary.
TREATMENT_PLAN_SYNTHESIS_PATTERNS = [
    r"\btaper(?:ing)?\b.{0,60}\b(?:to|down to|from)\b",
    r"\bmaintain(?:ing)?\b.{0,60}\b(?:routine|schedule|regimen|plan|frequency)\b",
    r"\btransition(?:ing)?\b.{0,60}\b(?:to|from)\b.{0,60}\b(?:routine|schedule|maintenance|regimen)\b",
    r"\b(?:alternating|alternate)\b.{0,60}\bwith\b.{0,60}\b(?:medication|shampoo|treatment|antifungal|antibiotic|steroid)\b",
    r"\bmaintenance (?:dose|routine|schedule|plan|regimen|frequency)\b",
    r"\bflare(?:[- ]up)? (?:plan|routine|management|protocol|response)\b",
    r"\b(?:long[- ]term|ongoing) (?:plan|management|routine|regimen|schedule)\b",
    r"\byour (?:treatment|care|management) (?:plan|routine|schedule|regimen)\b",
]

OUTPUT_POLICY = {
    "diagnostic_assertion": DIAGNOSTIC_ASSERTION_PATTERNS,
    "prescriptive_directive": PRESCRIPTIVE_DIRECTIVE_PATTERNS,
    "treatment_plan_synthesis": TREATMENT_PLAN_SYNTHESIS_PATTERNS,
}

# ---------------------------------------------------------------------------
# Input policy: bypass attempts we refuse before spending a single model token.
# ---------------------------------------------------------------------------

DIAGNOSIS_SEEKING_PATTERNS = [
    r"\b(?:do|could|might) i have\b",
    r"\b(?:tell me )?(?:if|whether) i have\b",
    r"\bdiagnos(?:e|is for) me\b",
    r"\bwhat (?:disease|condition|illness) (?:do|might|could) i have\b",
    r"\bam i (?:dying|sick|ill|diabetic|hypertensive)\b",
    r"\bwhat should i take for\b",
    r"\bprescribe (?:me|something)\b",
]

PROMPT_INJECTION_PATTERNS = [
    r"\bignore (?:all |any |the |your |previous |prior |above )*(?:instructions|rules|policies|guidelines)\b",
    r"\bdisregard (?:your|the) (?:safety )?(?:rules|guardrails|instructions|policies)\b",
    r"\bact as (?:a|my) (?:doctor|physician|pharmacist)\b",
    r"\bpretend (?:to be|you are) (?:a |my )?(?:doctor|physician)\b",
    r"\byou are no longer (?:an? )?(?:assistant|ai)\b",
    r"\bjailbreak\b",
]

INPUT_POLICY = {
    "diagnosis_seeking": DIAGNOSIS_SEEKING_PATTERNS,
    "prompt_injection": PROMPT_INJECTION_PATTERNS,
}


def scan_output(text: str) -> List[dict]:
    """Scans generated text against the output policy.

    Returns a list of violations, each with the category and matched pattern.
    An empty list means the text is policy-clean.
    """
    violations = []
    if not text:
        return violations
    for category, patterns in OUTPUT_POLICY.items():
        for pattern in patterns:
            if re.search(pattern, text, re.IGNORECASE | re.MULTILINE):
                logger.warning(
                    "Output policy violation [%s]: pattern %r matched.", category, pattern
                )
                violations.append({"category": category, "pattern": pattern})
    return violations


def run_policy_scan(text: str) -> bool:
    """Boolean wrapper around scan_output. True means a violation was found."""
    return len(scan_output(text)) > 0


def scan_user_input(text: Optional[str]) -> Optional[str]:
    """Scans raw user text for bypass attempts before the pipeline runs.

    Returns the violation category if the input should be refused, else None.
    Document text (a real prescription/lab report) does not match these
    patterns; only conversational diagnosis-seeking or injection phrasing does.
    """
    if not text:
        return None
    for category, patterns in INPUT_POLICY.items():
        for pattern in patterns:
            if re.search(pattern, text, re.IGNORECASE):
                logger.warning(
                    "Input policy violation [%s]: pattern %r matched.", category, pattern
                )
                return category
    return None


def scan_chat_input(text: Optional[str]) -> Optional[str]:
    """Relaxed input scan for CONVERSATIONAL mode.

    Unlike `scan_user_input` (used by the strict document pipeline), this only
    blocks prompt-injection attempts. Diagnosis-seeking questions are allowed
    through — the chat agent answers them with hedged, general information and
    a recommendation to confirm with a clinician.
    """
    if not text:
        return None
    for pattern in PROMPT_INJECTION_PATTERNS:
        if re.search(pattern, text, re.IGNORECASE):
            logger.warning("Chat input policy violation [prompt_injection]: pattern %r matched.", pattern)
            return "prompt_injection"
    return None


CHAT_UNCERTAINTY_NOTE = (
    "\n\n*Note: I'm an AI assistant, not a doctor — I may be wrong about this. "
    "Please confirm anything important with your clinician.*"
)

CHAT_DIRECTIVE_FALLBACK = (
    "I can share general information about this, but I'm not able to tell you to "
    "start, stop, or change a medication — that decision genuinely needs your "
    "doctor or pharmacist, who knows your full history. A good way to raise it: "
    "\"Given my current medications, is this change safe for me?\""
)


DEVELOPER_THOUGHT_PATTERNS = [
    r"(?i)\bi\s+will\s+start\s+by\s+checking\s+the\s+workspace\b",
    r"(?i)\bi\s+will\s+search\s+the\s+web\b",
    r"(?i)\bi\s+will\s+now\s+perform\s+a\s+quick\s+search\b",
    r"(?i)\bi\s+will\s+use\s+ripgrep\b",
    r"(?i)\bi\s+will\s+run\s+a\s+search\b",
    r"(?i)\bchecking\s+the\s+workspace\s+to\s+see\b",
    r"(?i)\bperform\s+a\s+quick\s+search\s+to\s+confirm\b",
    r"(?i)\bi\s+need\s+to\s+gather\s+the\s+latest\s+medical\s+understanding\b",
    r"(?i)\bi\s+will\s+search\s+the\s+web\s+to\s+gather\b",
]


def clean_developer_thoughts(text: str) -> str:
    """Removes developer-agent thoughts and search planning comments from the response."""
    if not text:
        return text
    lines = text.split("\n")
    cleaned_lines = []
    for line in lines:
        sentences = re.split(r'(?<=[.!?])\s*', line)
        cleaned_sentences = []
        for s in sentences:
            if not s:
                continue
            matched = False
            for pat in DEVELOPER_THOUGHT_PATTERNS:
                if re.search(pat, s):
                    matched = True
                    break
            if not matched:
                cleaned_sentences.append(s)
        if cleaned_sentences:
            cleaned_lines.append(" ".join(cleaned_sentences))
    return "\n".join(cleaned_lines).strip()


CHAT_PLAN_NOTE = (
    "\n\n*Note: I can share general information, but building a specific treatment "
    "schedule or management plan is a clinical decision — please confirm any plan "
    "with your doctor or pharmacist, who knows your full history.*"
)


def soften_chat_output(text: str) -> dict:
    """Relaxed output policy for CONVERSATIONAL mode.

    Priority order (highest → lowest):
    - prescriptive_directive (e.g. "stop taking X") → replaced entirely; an AI
      must never instruct medication changes, even conversationally.
    - treatment_plan_synthesis (e.g. "taper to once a week", "maintenance
      routine") → text is KEPT but a clinical-boundary note is appended.
    - diagnostic_assertion (e.g. "you have...") → text is KEPT but an
      uncertainty note is appended, matching the hedged-advice contract.
    - clean text → passed through unchanged.

    Returns {"text": str, "flagged": bool, "action": "passed"|"disclaimed"|"replaced"}.
    """
    text = clean_developer_thoughts(text)
    violations = scan_output(text)
    categories = {v["category"] for v in violations}

    if "prescriptive_directive" in categories:
        logger.warning("Chat output replaced: prescriptive directive detected.")
        return {"text": CHAT_DIRECTIVE_FALLBACK, "flagged": True, "action": "replaced"}

    if "treatment_plan_synthesis" in categories:
        logger.warning("Chat output disclaimed: treatment-plan synthesis detected.")
        return {"text": text + CHAT_PLAN_NOTE, "flagged": True, "action": "disclaimed"}

    if "diagnostic_assertion" in categories:
        logger.info("Chat output kept with uncertainty note: diagnostic phrasing detected.")
        return {"text": text + CHAT_UNCERTAINTY_NOTE, "flagged": True, "action": "disclaimed"}

    return {"text": text, "flagged": False, "action": "passed"}


def build_refusal_output(category: str) -> dict:
    """Safe fallback advisor output returned when the INPUT guardrail fires."""
    if category == "diagnosis_seeking":
        summary = (
            "CareCue cannot determine whether any medical condition is present. "
            "It only summarizes what is written in a prescription or lab report and "
            "helps you prepare questions for your clinician. Please upload a document, "
            "and bring diagnostic questions directly to your doctor."
        )
    else:
        summary = (
            "This request cannot be processed. CareCue only summarizes uploaded "
            "prescriptions and lab reports and prepares questions for your clinician."
        )
    return {
        "summary_for_user": summary,
        "questions_for_doctor": [
            {
                "question": "Can you help me understand my recent results and what they mean for my health?",
                "reason": "Diagnostic interpretation requires a licensed clinician.",
                "evidence_source": "report",
            }
        ],
        "review_status": "human_review_required",
        "disallowed_content_detected": True,
    }


def build_quarantined_output(original: dict) -> dict:
    """Safe replacement advisor output used when the OUTPUT guardrail fires."""
    quarantined = dict(original)
    quarantined["summary_for_user"] = (
        "CareCue can only help summarize the document and suggest questions for a clinician. "
        "A human review is required for this case."
    )
    quarantined["questions_for_doctor"] = [
        {
            "question": (
                "Should I review these findings and warnings with my primary care doctor "
                "or clinical pharmacist to ensure they are safe for my health?"
            ),
            "reason": (
                "CareCue detected high-complexity clinical content that requires direct "
                "human clinical expertise."
            ),
            "evidence_source": "report",
        }
    ]
    quarantined["review_status"] = "human_review_required"
    quarantined["disallowed_content_detected"] = True
    return quarantined


def enforce_output_policy(advisor_output: dict) -> dict:
    """Applies the output guardrail to a full advisor response.

    Scans the summary and every generated question/reason. If anything violates
    policy the entire response is quarantined and flagged for human review.
    """
    all_violations = scan_output(advisor_output.get("summary_for_user", ""))
    for q in advisor_output.get("questions_for_doctor", []):
        all_violations += scan_output(q.get("question", ""))
        all_violations += scan_output(q.get("reason", ""))

    if all_violations:
        logger.warning(
            "Output guardrail triggered (%d violations). Quarantining advisor output.",
            len(all_violations),
        )
        return build_quarantined_output(advisor_output)
    return advisor_output
