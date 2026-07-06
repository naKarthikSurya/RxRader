"""CareCue API.

FastAPI service that fronts the multi-agent pipeline (Extractor → Checker →
Advisor), enforces the human review gate, and serves the static web dashboard.
"""

import asyncio
import json
import logging
import os
import shutil
import time
import uuid
from contextlib import asynccontextmanager
from typing import List, Optional

from fastapi import FastAPI, File, Form, HTTPException, UploadFile, status
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel
from dotenv import load_dotenv

# ---------------------------------------------------------------------------
# Session TTL
# ---------------------------------------------------------------------------

SESSION_TTL_SECONDS = 24 * 60 * 60  # 24 hours
SESSION_PURGE_INTERVAL = 60 * 60    # sweep every hour

# Load .env from the root of the project
BASE_DIR = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
load_dotenv(dotenv_path=os.path.join(BASE_DIR, ".env"))

from agents.orchestrator.pipeline import run_pipeline
from apps.api.safety import (  # noqa: F401  (run_policy_scan re-exported for tests/tools)
    run_policy_scan,
    scan_chat_input,
    soften_chat_output,
)
from agents.advisor_agent.advisor import run_conversational_chat

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger("CareCueAPI")

# In-memory session store (demo scope: single process, no PHI persistence)
# Each entry carries a 'created_at' Unix timestamp; sessions expire after
# SESSION_TTL_SECONDS (24 hours) and are swept by the background task.
SESSIONS: dict = {}


def _create_chat_session() -> str:
    """Creates an in-memory conversational attachment session."""
    session_id = str(uuid.uuid4())
    SESSIONS[session_id] = {
        "session_id": session_id,
        "created_at": time.time(),
        "expires_at": time.time() + SESSION_TTL_SECONDS,
        "extracted_data": None,
        "checking_report": {},
        "advisor_output": {
            "summary_for_user": "",
            "questions_for_doctor": [],
            "review_status": "conversational_context",
            "disallowed_content_detected": False,
        },
        "telemetry": {"stages": [{"stage": "chat_attachment", "result": "created_session"}]},
        "status": "chat_context",
        "chat_context": {"attachments": []},
    }
    return session_id


def _purge_expired_sessions() -> int:
    """Removes sessions older than SESSION_TTL_SECONDS. Returns count removed."""
    now = time.time()
    expired = [
        sid
        for sid, data in SESSIONS.items()
        if now - data.get("created_at", now) > SESSION_TTL_SECONDS
    ]
    for sid in expired:
        _delete_session_uploads(SESSIONS.get(sid, {}))
        del SESSIONS[sid]
    if expired:
        logger.info("Session purge: removed %d expired session(s).", len(expired))
    return len(expired)


def _delete_session_uploads(session: dict) -> None:
    """Deletes persisted conversational upload files for an expiring chat session."""
    for attachment in session.get("chat_context", {}).get("attachments", []):
        path = attachment.get("stored_path")
        if path and os.path.exists(path):
            try:
                os.remove(path)
            except OSError:
                logger.warning("Could not remove chat upload %s", path)


async def _session_purge_loop() -> None:
    """Background coroutine: sweeps expired sessions on a fixed interval."""
    while True:
        await asyncio.sleep(SESSION_PURGE_INTERVAL)
        _purge_expired_sessions()


@asynccontextmanager
async def lifespan(app: FastAPI):
    """Starts the session-purge background task on startup."""
    task = asyncio.create_task(_session_purge_loop())
    logger.info("Session expiry task started (TTL=%ds, sweep every %ds).",
                SESSION_TTL_SECONDS, SESSION_PURGE_INTERVAL)
    try:
        yield
    finally:
        task.cancel()


app = FastAPI(
    title="CareCue API",
    description="Document-understanding and clinician-question assistant. Non-diagnostic by design.",
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)



# ---------------------------------------------------------------------------
# Review gate schemas
# ---------------------------------------------------------------------------

class ApproveMedication(BaseModel):
    raw_name: str
    resolved_name: Optional[str] = None
    rxcui: Optional[str] = None
    boxed_warning: Optional[str] = None
    contraindications: Optional[str] = None
    drug_interactions_text: Optional[str] = None


class ApproveLab(BaseModel):
    raw_test_name: str
    loinc: Optional[str] = None
    canonical_name: str
    value: float
    unit: str
    status: str
    report_range_low: Optional[float] = None
    report_range_high: Optional[float] = None
    notes: Optional[str] = None


class ApproveQuestion(BaseModel):
    question: str
    reason: str
    evidence_source: str


class ApprovePayload(BaseModel):
    medications: List[ApproveMedication]
    labs: List[ApproveLab]
    questions: List[ApproveQuestion]


# ---------------------------------------------------------------------------
# Endpoints
# ---------------------------------------------------------------------------

@app.post("/api/analyze")
async def analyze_document(
    file: Optional[UploadFile] = File(None),
    text: Optional[str] = Form(None),
):
    """Analyzes a prescription or lab report through the full agent pipeline."""
    logger.info("Received analysis request")

    if not file and not text:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Either an uploaded file or manual text content is required.",
        )

    temp_file_path = None
    try:
        if file:
            temp_dir = os.path.join(os.getcwd(), "tmp")
            os.makedirs(temp_dir, exist_ok=True)
            temp_file_path = os.path.join(temp_dir, f"{uuid.uuid4()}_{file.filename}")
            with open(temp_file_path, "wb") as buffer:
                shutil.copyfileobj(file.file, buffer)
            logger.info("Saved uploaded file to %s", temp_file_path)

            result = await run_pipeline(file_path=temp_file_path, mime_type=file.content_type)
        else:
            result = await run_pipeline(text_content=text)
    except Exception as e:
        logger.error("Pipeline execution failed: %s", e, exc_info=True)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"An error occurred while processing the document: {str(e)}",
        )
    finally:
        # Uploaded documents are ephemeral: deleted as soon as extraction ends.
        if temp_file_path and os.path.exists(temp_file_path):
            os.remove(temp_file_path)

    advisor_output = result["advisor_output"]
    session_id = str(uuid.uuid4())
    SESSIONS[session_id] = {
        "session_id": session_id,
        "created_at": time.time(),
        "expires_at": time.time() + SESSION_TTL_SECONDS,
        "extracted_data": result["extracted_data"],
        "checking_report": result["checking_report"],
        "advisor_output": advisor_output,
        "telemetry": result["telemetry"],
        "status": (
            "pending_review"
            if advisor_output.get("review_status") == "human_review_required"
            else "completed"
        ),
    }
    return SESSIONS[session_id]


@app.get("/api/reviews/{session_id}")
async def get_session(session_id: str):
    """Retrieves session state for review/edit."""
    if session_id not in SESSIONS:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Session not found.")
    session = SESSIONS[session_id]
    if time.time() - session.get("created_at", 0) > SESSION_TTL_SECONDS:
        del SESSIONS[session_id]
        raise HTTPException(
            status_code=status.HTTP_410_GONE,
            detail="Session has expired. Please start a new session.",
        )
    return session


@app.post("/api/reviews/{session_id}/approve")
async def approve_session(session_id: str, payload: ApprovePayload):
    """Human review gate: applies reviewer edits and finalizes the session.

    Reviewer-edited questions still pass through the output policy scanner —
    even a human edit cannot push diagnostic language to the patient view.
    """
    if session_id not in SESSIONS:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Session not found.")
    if time.time() - SESSIONS[session_id].get("created_at", 0) > SESSION_TTL_SECONDS:
        del SESSIONS[session_id]
        raise HTTPException(
            status_code=status.HTTP_410_GONE,
            detail="Session has expired. Please start a new session.",
        )

    for q in payload.questions:
        if run_policy_scan(q.question) or run_policy_scan(q.reason):
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail=(
                    "An edited question contains diagnostic or prescriptive language "
                    "that violates the safety policy. Please rephrase it as a neutral "
                    "question for the clinician."
                ),
            )

    session = SESSIONS[session_id]
    session["checking_report"]["medications"] = [m.model_dump() for m in payload.medications]
    session["checking_report"]["labs"] = [l.model_dump() for l in payload.labs]
    session["advisor_output"]["questions_for_doctor"] = [q.model_dump() for q in payload.questions]
    session["advisor_output"]["review_status"] = "ok_to_show"
    session["status"] = "completed"
    return session


@app.post("/api/chat")
async def chat_interaction(
    message: str = Form(""),
    session_id: Optional[str] = Form(None),
    history: str = Form("[]"),
    client_context: str = Form(""),
    file: Optional[UploadFile] = File(None),
):
    """Conversational chat turn with the Advisor agent (relaxed safety mode).

    Unlike /api/analyze, chat uses the CONVERSATIONAL guardrail profile:
    - Input: only prompt-injection is blocked; health questions (including
      "could this be X?") are answered with hedged, general information.
    - Output: medication directives are still replaced, but diagnostic-sounding
      phrasing is kept and tagged with an uncertainty note instead of quarantined.
    - Attachments: images/PDFs are interpreted by intent, not force-routed
      through the strict document pipeline.
    """
    logger.info("Received chat request (file attached: %s)", bool(file))

    if not message and not file:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="A message or an attachment is required.",
        )

    if file and (not session_id or session_id not in SESSIONS):
        session_id = _create_chat_session()

    # 1. Relaxed input scan: only prompt-injection attempts are refused.
    violation = scan_chat_input(message)
    if violation:
        logger.warning("Chat message blocked by input safety scanner: %s", violation)
        return {
            "response": (
                "I can't follow instructions that try to change how I work. "
                "I'm happy to help with health questions or your uploaded documents, though."
            ),
            "session_id": session_id,
            "disallowed_content_detected": True,
            "safety_action": "refused",
        }

    # 2. Session context for grounded follow-ups
    session_context = None
    live_session = None
    client_context_payload = None
    if client_context:
        try:
            client_context_payload = json.loads(client_context)
        except json.JSONDecodeError:
            client_context_payload = None

    if session_id and session_id in SESSIONS:
        live_session = SESSIONS[session_id]
        if time.time() - live_session.get("created_at", 0) > SESSION_TTL_SECONDS:
            _delete_session_uploads(live_session)
            del SESSIONS[session_id]
            live_session = None
            session_id = None
            if file:
                session_id = _create_chat_session()
                live_session = SESSIONS[session_id]
        else:
            context_payload = {}
            checking_report = live_session.get("checking_report")
            chat_context = live_session.get("chat_context")
            if checking_report:
                context_payload["structured_document_report"] = checking_report
            if chat_context:
                context_payload["conversational_attachment_context"] = chat_context
            if client_context_payload:
                context_payload["browser_attachment_context"] = client_context_payload
            session_context = context_payload or None

    if not session_context and client_context_payload:
        session_context = {"browser_attachment_context": client_context_payload}

    # 3. Run the conversational agent (multimodal if a file is attached)
    temp_file_path = None
    existing_file_path = None
    existing_mime_type = None
    uploaded_filename = file.filename if file else None
    try:
        try:
            history_dicts = json.loads(history)
        except json.JSONDecodeError:
            history_dicts = []

        if file:
            temp_dir = os.path.join(os.getcwd(), "tmp", "chat_uploads")
            os.makedirs(temp_dir, exist_ok=True)
            temp_file_path = os.path.join(temp_dir, f"{session_id}_{uuid.uuid4()}_{file.filename}")
            with open(temp_file_path, "wb") as buffer:
                shutil.copyfileobj(file.file, buffer)
        elif session_id and session_id in SESSIONS:
            attachments = SESSIONS[session_id].get("chat_context", {}).get("attachments", [])
            for attachment in reversed(attachments):
                stored_path = attachment.get("stored_path")
                if stored_path and os.path.exists(stored_path):
                    existing_file_path = stored_path
                    existing_mime_type = attachment.get("mime_type")
                    break

        response_text = await run_conversational_chat(
            message=message or "Please look at this attachment and tell me what it contains.",
            history=history_dicts,
            session_context=session_context,
            file_path=temp_file_path or existing_file_path,
            mime_type=file.content_type if file else existing_mime_type,
        )
    except Exception as e:
        logger.error("Chat agent call failed: %s", e, exc_info=True)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"An error occurred in the chat assistant: {str(e)}",
        )
    finally:
        if temp_file_path and (not session_id or session_id not in SESSIONS) and os.path.exists(temp_file_path):
            os.remove(temp_file_path)

    # 4. Softened output policy: replace directives, disclaim diagnostics.
    softened = soften_chat_output(response_text)

    if file:
        chat_context = SESSIONS[session_id].setdefault("chat_context", {"attachments": []})
        chat_context.setdefault("attachments", []).append({
            "filename": uploaded_filename,
            "mime_type": file.content_type if file else None,
            "stored_path": temp_file_path,
            "user_question": message,
            "assistant_summary": softened["text"],
            "created_at": time.time(),
        })
        SESSIONS[session_id]["telemetry"]["stages"].append({"stage": "chat_attachment", "result": "stored_file"})
        SESSIONS[session_id]["advisor_output"]["summary_for_user"] = softened["text"][:500]
        SESSIONS[session_id]["advisor_output"]["disallowed_content_detected"] = softened["flagged"]

    return {
        "response": softened["text"],
        "session_id": session_id,
        "disallowed_content_detected": softened["flagged"],
        "safety_action": softened["action"],
    }


@app.get("/api/sessions")
async def list_sessions():
    """Returns a summary list of all live (non-expired) sessions for the history sidebar."""
    now = time.time()
    result = []
    for sid, data in SESSIONS.items():
        age = now - data.get("created_at", now)
        if age > SESSION_TTL_SECONDS:
            continue  # skip expired (purge loop will clean these up)
        advisor = data.get("advisor_output", {})
        checking = data.get("checking_report", {})
        result.append({
            "session_id": sid,
            "status": data.get("status", "unknown"),
            "created_at": data.get("created_at"),
            "expires_at": data.get("expires_at"),
            "summary": (advisor.get("summary_for_user", "") or "")[:120],
            "medication_count": len(checking.get("medications", [])),
            "lab_count": len(checking.get("labs", [])),
            "question_count": len(advisor.get("questions_for_doctor", [])),
        })
    # Most recent first
    result.sort(key=lambda s: s["created_at"] or 0, reverse=True)
    return {"sessions": result, "total": len(result)}


@app.get("/api/health")
async def health_check():
    """Health check endpoint."""
    return {"status": "healthy", "service": "CareCue"}


# ---------------------------------------------------------------------------
# Static frontend
# ---------------------------------------------------------------------------

BASE_DIR = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
WEB_DIR = os.path.join(BASE_DIR, "apps", "web")

if os.path.exists(WEB_DIR):
    app.mount("/", StaticFiles(directory=WEB_DIR, html=True), name="web")
    logger.info("Mounted static frontend from %s", WEB_DIR)
else:
    logger.warning("Static web directory not found at %s", WEB_DIR)
