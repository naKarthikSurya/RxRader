// Current Session State
let currentSession = null;
let activeTab = 'meds';
let chatHistory = [];
let chatAttachmentContext = [];

let activeFile = null;

const timeline = document.getElementById('chat-timeline');

function escapeHtml(value) {
    return String(value ?? '').replace(/[&<>"']/g, char => ({
        '&': '&amp;',
        '<': '&lt;',
        '>': '&gt;',
        '"': '&quot;',
        "'": '&#039;'
    }[char]));
}

// View Switching Functions
function showChatView() {
    document.getElementById('landing-view').classList.add('hidden');
    document.getElementById('chat-view').classList.remove('hidden');
    updateHeaderForView('chat');
    scrollToBottom();
}

function showLandingView() {
    document.getElementById('chat-view').classList.add('hidden');
    document.getElementById('landing-view').classList.remove('hidden');
    updateHeaderForView('landing');
}

function focusChatInput() {
    document.getElementById('chat-input').focus();
}

// File Attachment Trigger
function triggerFileInput() {
    document.getElementById('chat-file-input').click();
}

function handleChatFileSelect() {
    const fileInput = document.getElementById('chat-file-input');
    if (fileInput.files.length > 0) {
        activeFile = fileInput.files[0];
        
        // Show file chip in input area
        const previewArea = document.getElementById('file-preview-area');
        const previewName = document.getElementById('file-preview-name');
        previewName.textContent = activeFile.name;
        previewArea.classList.remove('hidden');
        
        // Update input placeholder
        const chatInput = document.getElementById('chat-input');
        chatInput.placeholder = "Ask about this file, or press Enter alone for full analysis...";
        chatInput.focus();
    }
}

function clearFileSelection(event) {
    if (event) {
        event.stopPropagation();
        event.preventDefault();
    }
    const fileInput = document.getElementById('chat-file-input');
    fileInput.value = '';
    activeFile = null;
    
    const previewArea = document.getElementById('file-preview-area');
    previewArea.classList.add('hidden');
    
    const chatInput = document.getElementById('chat-input');
    chatInput.placeholder = "Ask a question or select a document to analyze...";
}

// Layout Initialization
function initLayout() {
    // Basic setup, no sidebar checks required
}

// Helper to append chat messages
function appendUserMessage(content) {
    const msg = document.createElement('div');
    msg.className = 'chat-message user';
    msg.innerHTML = `
        <div class="avatar"><i class="fa-solid fa-user"></i></div>
        <div class="message-bubble">${content}</div>
    `;
    timeline.appendChild(msg);
    scrollToBottom();
}

function appendAssistantMessage(content, isHTML = false) {
    const msg = document.createElement('div');
    msg.className = 'chat-message assistant';
    
    let renderedContent = content;
    if (!isHTML) {
        if (typeof marked !== 'undefined') {
            renderedContent = marked.parse(content);
        } else {
            renderedContent = `<p>${content.replace(/\n/g, '<br>')}</p>`;
        }
    }
    
    msg.innerHTML = `
        <div class="avatar"><i class="fa-solid fa-user-doctor"></i></div>
        <div class="message-bubble">${renderedContent}</div>
    `;
    timeline.appendChild(msg);
    scrollToBottom();
}

function scrollToBottom() {
    timeline.scrollTop = timeline.scrollHeight;
}

// Document Analysis Runner
async function runDocumentAnalysis(file, accompanyingText = "") {
    chatHistory = [];
    currentSession = null;
    
    // 1. Append user upload card
    appendUserMessage(`<i class="fa-solid fa-file-invoice"></i> Uploaded document: <strong>${escapeHtml(file.name)}</strong>${accompanyingText ? `<br><span style="font-size: 0.85rem; color: var(--text-secondary); margin-top: 5px; display: block;">"${escapeHtml(accompanyingText)}"</span>` : ''}`);
    
    // Clear preview chip
    clearFileSelection();
    
    // 2. Add Loader bubble
    const loaderId = 'loader-' + Date.now();
    const loaderBubble = document.createElement('div');
    loaderBubble.className = 'chat-loader';
    loaderBubble.id = loaderId;
    loaderBubble.innerHTML = `
        <div class="loader-spinner">
            <i class="fa-solid fa-spinner fa-spin" style="color: var(--color-calm-teal);"></i>
            <span>Analyzing Document...</span>
        </div>
        <ul class="loader-steps">
            <li id="step-extract" class="active"><i class="fa-solid fa-circle-notch fa-spin"></i> Extracting clinical entities...</li>
            <li id="step-verify"><i class="fa-regular fa-circle"></i> Normalizing references (RxNorm/LOINC)...</li>
            <li id="step-advise"><i class="fa-regular fa-circle"></i> Structuring patient safety questions...</li>
        </ul>
    `;
    timeline.appendChild(loaderBubble);
    scrollToBottom();
    
    // Trigger steps timeline
    const extractLi = loaderBubble.querySelector('#step-extract');
    const verifyLi = loaderBubble.querySelector('#step-verify');
    const adviseLi = loaderBubble.querySelector('#step-advise');
    
    setTimeout(() => {
        extractLi.className = 'done';
        extractLi.innerHTML = '<i class="fa-solid fa-circle-check"></i> Extracted clinical entities.';
        verifyLi.className = 'active';
        verifyLi.innerHTML = '<i class="fa-solid fa-circle-notch fa-spin"></i> Normalizing references (RxNorm/LOINC)...';
    }, 2000);
    
    setTimeout(() => {
        verifyLi.className = 'done';
        verifyLi.innerHTML = '<i class="fa-solid fa-circle-check"></i> Normalized references.';
        adviseLi.className = 'active';
        adviseLi.innerHTML = '<i class="fa-solid fa-circle-notch fa-spin"></i> Structuring patient safety questions...';
    }, 4500);

    // Call API
    const formData = new FormData();
    formData.append('file', file);
    if (accompanyingText) {
        formData.append('text', accompanyingText);
    }
    
    try {
        const response = await fetch('/api/analyze', {
            method: 'POST',
            body: formData
        });
        
        if (!response.ok) {
            const err = await response.json();
            throw new Error(err.detail || "Analysis failed.");
        }
        
        const data = await response.json();
        currentSession = data;
        
        // Wait buffer for visual polish
        setTimeout(() => {
            document.getElementById(loaderId).remove();
            renderReviewCard();
        }, 6000);
        
    } catch (error) {
        document.getElementById(loaderId).remove();
        appendAssistantMessage(`<i class="fa-solid fa-circle-exclamation" style="color: var(--danger-text)"></i> Analysis failed: ${error.message}`);
    }
}

// Render the Clinical Review Card
function renderReviewCard() {
    const reviewCard = document.createElement('div');
    reviewCard.className = 'message-card';
    reviewCard.id = 'review-card-element';
    
    const reviewStatus = currentSession.advisor_output.review_status;
    const badgeClass = reviewStatus === 'human_review_required' ? 'badge-warning' : 'badge-success';
    const badgeText = reviewStatus === 'human_review_required' ? 'Review Required' : 'Auto-Approved';

    reviewCard.innerHTML = `
        <div class="card-header">
            <div>
                <h3><i class="fa-solid fa-clipboard-check"></i> Clinical Review Gate</h3>
                <p class="card-desc">Verify or edit extracted items before generating the patient checklist.</p>
            </div>
            <span class="badge ${badgeClass}">${badgeText}</span>
        </div>
        
        <div class="tabs-row">
            <button class="tab-btn active" id="tab-meds-btn" onclick="switchReviewTab('meds')">Medications</button>
            <button class="tab-btn" id="tab-labs-btn" onclick="switchReviewTab('labs')">Lab Panel</button>
        </div>
        
        <!-- Meds Subpanel -->
        <div class="tab-panel" id="panel-meds">
            <div class="table-container">
                <table id="meds-table">
                    <thead>
                        <tr>
                            <th>Extracted Name</th>
                            <th>RxNorm / Active Ingredients</th>
                            <th>Label Warnings</th>
                            <th style="width: 50px;"></th>
                        </tr>
                    </thead>
                    <tbody></tbody>
                </table>
            </div>
            <button class="btn btn-outline btn-sm" onclick="addMedRow()" style="margin-top: 10px;">
                <i class="fa-solid fa-plus"></i> Add Medication
            </button>
        </div>

        <!-- Labs Subpanel -->
        <div class="tab-panel hidden" id="panel-labs">
            <div class="table-container">
                <table id="labs-table">
                    <thead>
                        <tr>
                            <th>Extracted Test</th>
                            <th>LOINC Code</th>
                            <th>Value</th>
                            <th>Ref Range & Unit</th>
                            <th>Status</th>
                            <th style="width: 50px;"></th>
                        </tr>
                    </thead>
                    <tbody></tbody>
                </table>
            </div>
            <button class="btn btn-outline btn-sm" onclick="addLabRow()" style="margin-top: 10px;">
                <i class="fa-solid fa-plus"></i> Add Lab Test
            </button>
        </div>
        
        <div class="card-actions" style="display: flex; justify-content: flex-end; border-top: 1px solid var(--border-color); padding-top: 1rem;">
            <button class="btn btn-secondary" onclick="approveEdits()" id="approve-btn">
                <i class="fa-solid fa-circle-check"></i> Approve & Generate Patient Outputs
            </button>
        </div>
    `;
    
    timeline.appendChild(reviewCard);
    
    // Fill Tables
    populateReviewTables();
    switchReviewTab('meds');
    scrollToBottom();
}

function switchReviewTab(tab) {
    activeTab = tab;
    const medsBtn = document.getElementById('tab-meds-btn');
    const labsBtn = document.getElementById('tab-labs-btn');
    const medsPanel = document.getElementById('panel-meds');
    const labsPanel = document.getElementById('panel-labs');
    
    if (tab === 'meds') {
        medsBtn.classList.add('active');
        labsBtn.classList.remove('active');
        medsPanel.classList.remove('hidden');
        labsPanel.classList.add('hidden');
    } else {
        labsBtn.classList.add('active');
        medsBtn.classList.remove('active');
        labsPanel.classList.remove('hidden');
        medsPanel.classList.add('hidden');
    }
}

function populateReviewTables() {
    // Fill Meds
    const medsBody = document.querySelector('#meds-table tbody');
    medsBody.innerHTML = '';
    const medications = currentSession.checking_report?.medications || [];
    
    medications.forEach((med, idx) => {
        const row = document.createElement('tr');
        row.innerHTML = `
            <td><input type="text" value="${med.raw_name || ''}" class="med-raw-name" data-idx="${idx}"></td>
            <td>
                <input type="text" value="${med.resolved_name || ''}" class="med-resolved-name" data-idx="${idx}" placeholder="Canonical Name">
                <input type="text" value="${med.rxcui || ''}" class="med-rxcui" data-idx="${idx}" placeholder="RxCUI" style="margin-top: 5px; font-family: monospace;">
            </td>
            <td>
                <input type="text" value="${med.boxed_warning || med.drug_interactions_text || ''}" class="med-warning" data-idx="${idx}" placeholder="No warnings flagged">
            </td>
            <td class="action-cell">
                <i class="fa-solid fa-trash delete-row-btn" onclick="deleteMedRow(${idx})"></i>
            </td>
        `;
        medsBody.appendChild(row);
    });
    
    // Fill Labs
    const labsBody = document.querySelector('#labs-table tbody');
    labsBody.innerHTML = '';
    const labs = currentSession.checking_report?.labs || [];
    
    labs.forEach((lab, idx) => {
        const row = document.createElement('tr');
        
        let statusClass = 'badge-success';
        if (lab.status === 'high' || lab.status === 'low') statusClass = 'badge-warning';
        if (lab.status === 'unknown_range') statusClass = 'badge-info';

        row.innerHTML = `
            <td><input type="text" value="${lab.raw_test_name || ''}" class="lab-raw-name" data-idx="${idx}"></td>
            <td><input type="text" value="${lab.loinc || ''}" class="lab-loinc" data-idx="${idx}" style="font-family: monospace;"></td>
            <td><input type="number" step="any" value="${lab.value || 0}" class="lab-value" data-idx="${idx}"></td>
            <td>
                <div style="display: flex; gap: 4px;">
                    <input type="number" step="any" value="${lab.report_range_low !== null ? lab.report_range_low : ''}" class="lab-range-low" data-idx="${idx}" placeholder="Min">
                    <input type="number" step="any" value="${lab.report_range_high !== null ? lab.report_range_high : ''}" class="lab-range-high" data-idx="${idx}" placeholder="Max">
                    <input type="text" value="${lab.unit || ''}" class="lab-unit" data-idx="${idx}" placeholder="Unit" style="width: 45px;">
                </div>
            </td>
            <td><span class="badge ${statusClass}">${lab.status.toUpperCase()}</span></td>
            <td class="action-cell">
                <i class="fa-solid fa-trash delete-row-btn" onclick="deleteLabRow(${idx})"></i>
            </td>
        `;
        labsBody.appendChild(row);
    });
}

// Table Edit Functions
function deleteMedRow(idx) {
    currentSession.checking_report.medications.splice(idx, 1);
    populateReviewTables();
}

function addMedRow() {
    if (!currentSession.checking_report.medications) currentSession.checking_report.medications = [];
    currentSession.checking_report.medications.push({
        raw_name: "New Medication",
        resolved_name: "",
        rxcui: "",
        boxed_warning: "",
        contraindications: "",
        drug_interactions_text: "",
        source: "manual"
    });
    populateReviewTables();
}

function deleteLabRow(idx) {
    currentSession.checking_report.labs.splice(idx, 1);
    populateReviewTables();
}

function addLabRow() {
    if (!currentSession.checking_report.labs) currentSession.checking_report.labs = [];
    currentSession.checking_report.labs.push({
        raw_test_name: "New Lab",
        loinc: "",
        canonical_name: "New Lab Test",
        value: 0.0,
        unit: "",
        status: "normal",
        report_range_low: null,
        report_range_high: null,
        notes: "",
        message: "Manual validation."
    });
    populateReviewTables();
}

// Approve Edits Submit
async function approveEdits() {
    const approveBtn = document.getElementById('approve-btn');
    approveBtn.disabled = true;
    approveBtn.innerHTML = '<i class="fa-solid fa-spinner fa-spin"></i> Approving edits...';
    
    // Gather values
    const medications = [];
    document.querySelectorAll('#meds-table tbody tr').forEach(row => {
        medications.push({
            raw_name: row.querySelector('.med-raw-name').value,
            resolved_name: row.querySelector('.med-resolved-name').value,
            rxcui: row.querySelector('.med-rxcui').value,
            boxed_warning: row.querySelector('.med-warning').value,
            contraindications: "",
            drug_interactions_text: row.querySelector('.med-warning').value
        });
    });

    const labs = [];
    document.querySelectorAll('#labs-table tbody tr').forEach(row => {
        const val = parseFloat(row.querySelector('.lab-value').value) || 0.0;
        const low = row.querySelector('.lab-range-low').value;
        const high = row.querySelector('.lab-range-high').value;
        labs.push({
            raw_test_name: row.querySelector('.lab-raw-name').value,
            loinc: row.querySelector('.lab-loinc').value,
            canonical_name: row.querySelector('.lab-raw-name').value,
            value: val,
            unit: row.querySelector('.lab-unit').value,
            status: row.querySelector('.badge').textContent.toLowerCase(),
            report_range_low: low !== "" ? parseFloat(low) : null,
            report_range_high: high !== "" ? parseFloat(high) : null,
            notes: ""
        });
    });

    // Capture standard questions list
    const questions = [];
    const questionsList = currentSession.advisor_output.questions_for_doctor || [];
    questionsList.forEach(q => {
        questions.push({
            question: q.question,
            reason: q.reason,
            evidence_source: q.evidence_source
        });
    });

    const payload = { medications, labs, questions };

    try {
        const response = await fetch(`/api/reviews/${currentSession.session_id}/approve`, {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify(payload)
        });

        if (!response.ok) throw new Error("Approval failed.");

        const data = await response.json();
        currentSession = data;
        
        // Remove the review card block to proceed cleanly in chat
        document.getElementById('review-card-element').remove();
        
        // Show Approved header badge
        const approvedBadge = document.getElementById('approved-badge');
        if (approvedBadge) approvedBadge.classList.remove('hidden');
        const headerApprovedBadge = document.getElementById('header-approved-badge');
        if (headerApprovedBadge) headerApprovedBadge.classList.remove('hidden');
        
        // Render Final Conversational Outputs
        renderFinalChatResponse();
        
    } catch (error) {
        alert(error.message);
        approveBtn.disabled = false;
        approveBtn.innerHTML = '<i class="fa-solid fa-circle-check"></i> Approve & Generate Patient Outputs';
    }
}

// Final Patient Advisory Chat Message
function renderFinalChatResponse() {
    // 1. Message summary bubble
    const summaryParsed = typeof marked !== 'undefined' ? marked.parse(currentSession.advisor_output.summary_for_user) : `<p>${currentSession.advisor_output.summary_for_user}</p>`;
    appendAssistantMessage(`
        <p>I've finalized my verification check and compiled the patient summary. Here's a brief breakdown of what was verified in your documents:</p>
        <div class="summary-card" style="margin: 0.75rem 0;">
            ${summaryParsed}
        </div>
    `, true);

    // 2. Warnings Alerts bubble
    let hasAlerts = false;
    const warningsHTML = [];
    
    // Interactions
    const interactions = currentSession.checking_report?.interactions || [];
    interactions.forEach(flag => {
        hasAlerts = true;
        warningsHTML.push(`
            <div class="warning-card ${flag.severity.toLowerCase() === 'high' ? 'high' : 'medium'}">
                <i class="fa-solid fa-triangle-exclamation"></i>
                <div>
                    <h4>Interaction warning (${flag.severity} severity)</h4>
                    <p>${flag.description}</p>
                </div>
            </div>
        `);
    });

    // Labs abnormal status
    const labs = currentSession.checking_report?.labs || [];
    labs.forEach(lab => {
        if (lab.status === 'high' || lab.status === 'low') {
            hasAlerts = true;
            warningsHTML.push(`
                <div class="warning-card medium">
                    <i class="fa-solid fa-heart-pulse" style="color: var(--warning-text)"></i>
                    <div>
                        <h4>Abnormal Lab: ${lab.canonical_name} (${lab.status.toUpperCase()})</h4>
                        <p>${lab.message || 'Observation value is out of reference range.'}</p>
                    </div>
                </div>
            `);
        }
    });

    if (hasAlerts) {
        appendAssistantMessage(`
            <p><strong>Please note these warning alerts:</strong></p>
            <div class="warnings-container" style="margin-top: 0.5rem; display: flex; flex-direction: column; gap: 0.75rem;">
                ${warningsHTML.join('')}
            </div>
        `, true);
    }

    // 3. Questions checklist bubble
    const questions = currentSession.advisor_output.questions_for_doctor || [];
    const questionsHTML = [];
    
    questions.forEach((q, idx) => {
        questionsHTML.push(`
            <div class="question-item" data-idx="${idx}" tabindex="0" role="checkbox" aria-checked="true" onclick="toggleQuestionCheck(${idx})" onkeydown="handleQuestionKey(event, ${idx})">
                <div class="q-checkbox"><i class="fa-solid fa-check"></i></div>
                <div class="q-content">
                    <h4>${q.question}</h4>
                    <p>${q.reason}</p>
                    <span class="q-source">${q.evidence_source}</span>
                </div>
            </div>
        `);
    });

    appendAssistantMessage(`
        <p>Here is your personalized **Clinician Question Checklist**. Click on questions to unselect them, and click the button below to generate a printable copy to bring to your doctor.</p>
        <div class="questions-list" style="margin: 0.75rem 0; display: flex; flex-direction: column; gap: 0.75rem;">
            ${questionsHTML.join('')}
        </div>
        <button class="btn btn-primary" onclick="openPrintChecklist()" style="margin-top: 0.5rem; width: 100%;">
            <i class="fa-solid fa-file-pdf"></i> Generate Printable Checklist
        </button>
    `, true);
}

function toggleQuestionCheck(idx) {
    const card = document.querySelector(`.question-item[data-idx="${idx}"]`);
    if (card) {
        const isUnchecked = card.classList.toggle('checked');
        card.setAttribute('aria-checked', isUnchecked ? 'false' : 'true');
    }
}

function handleQuestionKey(event, idx) {
    if (event.key === ' ' || event.key === 'Enter') {
        event.preventDefault();
        toggleQuestionCheck(idx);
    }
}

let originalActiveTimelineElement = null;

function trapPrintOverlayFocus(event) {
    const overlay = document.getElementById('print-overlay');
    if (!overlay || overlay.classList.contains('hidden')) return;
    
    const focusableEls = Array.from(overlay.querySelectorAll('button, [tabindex="0"]'));
    if (focusableEls.length === 0) return;
    const firstEl = focusableEls[0];
    const lastEl = focusableEls[focusableEls.length - 1];
    
    if (event.key === 'Tab') {
        if (event.shiftKey) {
            if (document.activeElement === firstEl) {
                lastEl.focus();
                event.preventDefault();
            }
        } else {
            if (document.activeElement === lastEl) {
                firstEl.focus();
                event.preventDefault();
            }
        }
    } else if (event.key === 'Escape') {
        closePrintView();
    }
}

// Print & Export Overlay Functionality
function openPrintChecklist() {
    originalActiveTimelineElement = document.activeElement;
    const overlay = document.getElementById('print-overlay');
    const content = document.getElementById('print-content');
    
    // Filter questions that are checked
    const activeQuestions = [];
    document.querySelectorAll('.question-item:not(.checked)').forEach(card => {
        const idx = card.dataset.idx;
        const q = currentSession.advisor_output.questions_for_doctor[idx];
        activeQuestions.push(q);
    });

    if (activeQuestions.length === 0) {
        alert("Please select at least one question to print.");
        return;
    }

    let html = `
        <div style="border-bottom: 2px solid var(--border-color); padding-bottom: 1rem; margin-bottom: 1.5rem;">
            <p><strong>Patient Summary:</strong></p>
            <p style="color: var(--text-secondary); margin-top: 0.25rem;">${currentSession.advisor_output.summary_for_user}</p>
        </div>
        <h3>Checklist Questions for Your Clinician</h3>
        <p style="font-size: 0.75rem; color: var(--text-muted); margin-bottom: 1.25rem;">
            Print or take a screenshot of this list to discuss with your primary care provider.
        </p>
        <ul style="list-style: none; display: flex; flex-direction: column; gap: 1.25rem;">
    `;

    activeQuestions.forEach((q, idx) => {
        html += `
            <li style="border: 1px solid var(--border-color); padding: 1rem; border-radius: var(--radius-md); background: #fafaf8;">
                <div style="display: flex; gap: 10px; align-items: flex-start;">
                    <div style="width: 20px; height: 20px; border: 2px solid var(--border-color); border-radius: 4px; margin-top: 2px; flex-shrink: 0;"></div>
                    <div>
                        <h4 style="font-size: 0.875rem; font-weight: 600; margin-bottom: 0.25rem;">${q.question}</h4>
                        <p style="font-size: 0.75rem; color: var(--text-secondary);">${q.reason}</p>
                    </div>
                </div>
            </li>
        `;
    });

    html += `
        </ul>
        <div style="margin-top: 2.5rem; padding-top: 1rem; border-top: 1px solid var(--border-color); font-size: 0.7rem; color: var(--text-muted); text-align: center;">
            <p><strong>Disclaimer:</strong> CareCue is an informational triage support tool. It does not replace medical advice, diagnoses, or treatment decisions.</p>
        </div>
    `;

    content.innerHTML = html;
    overlay.classList.remove('hidden');
    document.addEventListener('keydown', trapPrintOverlayFocus);
    
    // Focus first button in print overlay
    setTimeout(() => {
        const firstBtn = overlay.querySelector('.print-actions button');
        if (firstBtn) firstBtn.focus();
    }, 50);
}

function closePrintView() {
    document.getElementById('print-overlay').classList.add('hidden');
    document.removeEventListener('keydown', trapPrintOverlayFocus);
    if (originalActiveTimelineElement) {
        originalActiveTimelineElement.focus();
    }
}

// Run layout initialization
document.addEventListener("DOMContentLoaded", () => {
    initLayout();
    setupHeaderEvents();
    updateHeaderForView('landing');
});

// Conversational Chat Bot Send Handler
async function sendChatMessage(event) {
    event.preventDefault();
    const chatInput = document.getElementById('chat-input');
    const message = chatInput.value.trim();

    // Attachment with no question → full structured analysis pipeline.
    // Attachment WITH a question → conversational chat that reads the file.
    if (activeFile && !message) {
        await runDocumentAnalysis(activeFile, message);
        return;
    }

    if (!message) return;

    const attachedFile = activeFile;
    if (attachedFile) {
        appendUserMessage(`<i class="fa-solid fa-paperclip"></i> <strong>${escapeHtml(attachedFile.name)}</strong><br>${escapeHtml(message)}`);
        clearFileSelection();
    } else {
        appendUserMessage(escapeHtml(message));
    }
    chatInput.value = '';

    // Append to chat history
    chatHistory.push({ role: "user", text: message });

    // 2. Typing indicator loader
    const typingIndicatorId = 'typing-' + Date.now();
    const typingBubble = document.createElement('div');
    typingBubble.className = 'chat-message assistant';
    typingBubble.id = typingIndicatorId;
    typingBubble.innerHTML = `
        <div class="avatar"><i class="fa-solid fa-user-doctor"></i></div>
        <div class="message-bubble" style="padding: 0.5rem 1rem;">
            <i class="fa-solid fa-ellipsis fa-bounce"></i>
        </div>
    `;
    timeline.appendChild(typingBubble);
    scrollToBottom();

    // 3. Make POST request to /api/chat (multipart so attachments can ride along)
    try {
        const formData = new FormData();
        formData.append('message', message);
        if (currentSession && currentSession.session_id) {
            formData.append('session_id', currentSession.session_id);
        }
        
        const historyPayload = chatHistory.slice(0, -1).map(h => ({
            role: h.role === 'model' ? 'model' : 'user',
            text: h.text
        }));
        formData.append('history', JSON.stringify(historyPayload));
        if (chatAttachmentContext.length > 0) {
            formData.append('client_context', JSON.stringify({
                attachments: chatAttachmentContext.slice(-3)
            }));
        }
        
        if (attachedFile) {
            formData.append('file', attachedFile);
        }

        const response = await fetch('/api/chat', {
            method: 'POST',
            body: formData
        });

        if (!response.ok) {
            throw new Error("Chat connection failed.");
        }

        const data = await response.json();
        if (data.session_id) {
            currentSession = {
                ...(currentSession || {}),
                session_id: data.session_id
            };
        }
        
        // Remove typing bubble
        const typingEl = document.getElementById(typingIndicatorId);
        if (typingEl) typingEl.remove();

        // 4. Render assistant response bubble
        appendAssistantMessage(data.response);
        if (attachedFile) {
            chatAttachmentContext.push({
                filename: attachedFile.name,
                user_question: message,
                assistant_summary: data.response,
                created_at: new Date().toISOString()
            });
        }
        
        // Append assistant response to chat history
        chatHistory.push({ role: "model", text: data.response });

    } catch (error) {
        const typingEl = document.getElementById(typingIndicatorId);
        if (typingEl) typingEl.remove();
        appendAssistantMessage(`<span style="color: var(--danger-text)"><i class="fa-solid fa-circle-exclamation"></i> Error: ${error.message}</span>`);
    }
}

// FAQ Accordion Toggle
function toggleFaq(item) {
    const activeItems = document.querySelectorAll('.faq-item.active');
    activeItems.forEach(el => {
        if (el !== item) {
            el.classList.remove('active');
            const btn = el.querySelector('.faq-question');
            if (btn) btn.setAttribute('aria-expanded', 'false');
        }
    });
    const isActive = item.classList.toggle('active');
    const btn = item.querySelector('.faq-question');
    if (btn) btn.setAttribute('aria-expanded', isActive ? 'true' : 'false');
}

// ===========================================================================
// Sessions History Sidebar
// ===========================================================================

let sidebarOpen = false;

function toggleSidebar() {
    const sidebar = document.getElementById('sessions-sidebar');
    if (sidebarOpen) {
        sidebar.classList.add('hidden');
        sidebarOpen = false;
    } else {
        sidebar.classList.remove('hidden');
        sidebarOpen = true;
        loadSessionHistory();
    }
}

function closeSidebar() {
    document.getElementById('sessions-sidebar').classList.add('hidden');
    sidebarOpen = false;
}

function formatRelativeTime(unixTs) {
    if (!unixTs) return '—';
    const diff = Math.floor((Date.now() / 1000) - unixTs);
    if (diff < 60)   return 'just now';
    if (diff < 3600) return `${Math.floor(diff / 60)}m ago`;
    if (diff < 86400)return `${Math.floor(diff / 3600)}h ago`;
    return `${Math.floor(diff / 86400)}d ago`;
}

function formatExpiresIn(expiresAtUnix) {
    if (!expiresAtUnix) return '';
    const secsLeft = Math.floor(expiresAtUnix - Date.now() / 1000);
    if (secsLeft <= 0) return 'Expired';
    if (secsLeft < 3600) return `Expires in ${Math.floor(secsLeft / 60)}m`;
    return `Expires in ${Math.floor(secsLeft / 3600)}h`;
}

async function loadSessionHistory() {
    const list = document.getElementById('sessions-list');
    try {
        const res = await fetch('/api/sessions');
        if (!res.ok) throw new Error('Could not load sessions');
        const data = await res.json();
        renderSessionList(list, data.sessions || []);
    } catch (e) {
        list.innerHTML = `<p class="sessions-empty" style="color:var(--danger-text)">Failed to load sessions.</p>`;
    }
}

function renderSessionList(container, sessions) {
    if (!sessions.length) {
        container.innerHTML = '<p class="sessions-empty">No past sessions yet.</p>';
        return;
    }
    container.innerHTML = sessions.map(s => {
        const isActive = currentSession && currentSession.session_id === s.session_id;
        const statusClass = (s.status || 'unknown').replace(/_/g, '_');
        const summary = s.summary
            ? s.summary + (s.summary.length >= 120 ? '…' : '')
            : '<em>No document summary</em>';
        const chips = [];
        if (s.medication_count) chips.push(`<span class="session-chip"><i class="fa-solid fa-pills"></i> ${s.medication_count} med${s.medication_count !== 1 ? 's' : ''}</span>`);
        if (s.lab_count)        chips.push(`<span class="session-chip"><i class="fa-solid fa-flask"></i> ${s.lab_count} lab${s.lab_count !== 1 ? 's' : ''}</span>`);
        if (s.question_count)   chips.push(`<span class="session-chip"><i class="fa-solid fa-circle-question"></i> ${s.question_count} Q</span>`);
        const expiryText = formatExpiresIn(s.expires_at);

        return `
        <div class="session-card${isActive ? ' active-session' : ''}"
             onclick="restoreSession('${s.session_id}')"
             title="Click to restore this session">
            <div class="session-card-header">
                <span class="session-time">${formatRelativeTime(s.created_at)}</span>
                <div class="session-status-dot ${statusClass}" title="${s.status}"></div>
            </div>
            <p class="session-summary">${summary}</p>
            ${chips.length ? `<div class="session-meta-chips">${chips.join('')}</div>` : ''}
            ${expiryText ? `<div class="session-expiry"><i class="fa-regular fa-clock"></i>${expiryText}</div>` : ''}
        </div>`;
    }).join('');
}

async function restoreSession(sessionId) {
    try {
        const res = await fetch(`/api/reviews/${sessionId}`);
        if (res.status === 410) {
            appendAssistantMessage('<i class="fa-solid fa-hourglass-end"></i> That session has expired after 24 hours. Starting a fresh session.');
            closeSidebar();
            startNewSession();
            return;
        }
        if (!res.ok) throw new Error('Session not found');
        const data = await res.json();
        currentSession = data;
        closeSidebar();
        // Show a brief restore notice in the chat
        appendAssistantMessage(
            `<i class="fa-solid fa-rotate-left"></i> Restored session from <strong>${formatRelativeTime(data.created_at)}</strong>. ` +
            `You can continue asking questions or upload a new document to start fresh.`
        );
    } catch (e) {
        appendAssistantMessage(`<span style="color:var(--danger-text)"><i class="fa-solid fa-circle-exclamation"></i> Could not restore session: ${e.message}</span>`);
    }
}

function startNewSession() {
    // Clear all client-side state
    currentSession = null;
    chatHistory = [];
    chatAttachmentContext = [];
    activeFile = null;

    // Clear file preview
    const previewArea = document.getElementById('file-preview-area');
    if (previewArea) previewArea.classList.add('hidden');
    const fileInput = document.getElementById('chat-file-input');
    if (fileInput) fileInput.value = '';
    const chatInput = document.getElementById('chat-input');
    if (chatInput) chatInput.placeholder = 'Ask a question or select a document to analyze...';

    // Clear approved badge
    const badge = document.getElementById('approved-badge');
    if (badge) badge.classList.add('hidden');
    const headerBadge = document.getElementById('header-approved-badge');
    if (headerBadge) headerBadge.classList.add('hidden');

    // Reset timeline to welcome message only
    timeline.innerHTML = `
        <div class="chat-message assistant">
            <div class="avatar"><i class="fa-solid fa-user-doctor"></i></div>
            <div class="message-bubble">
                <p>Hello! I'm <strong>CareCue</strong>, your safety-focused conversational companion. 🩺</p>
                <p>New session started. Upload a document or ask a health question to begin.</p>
                <div class="welcome-actions" style="margin-top:0.75rem;display:flex;gap:0.5rem;flex-wrap:wrap;">
                    <button class="btn btn-outline btn-sm" onclick="triggerFileInput()">
                        <i class="fa-solid fa-paperclip"></i> Upload Prescription/Lab Report
                    </button>
                    <button class="btn btn-outline btn-sm" onclick="focusChatInput()">
                        <i class="fa-solid fa-comments"></i> Ask a Health Question
                    </button>
                </div>
            </div>
        </div>`;
    scrollToBottom();
    closeSidebar();
}

// Mobile menu navigation states
let isMobileMenuOpen = false;
let headerFocusTrapElements = [];

function toggleMobileMenu() {
    const drawer = document.getElementById('mobile-nav-drawer');
    const toggleBtn = document.getElementById('menu-toggle-btn');
    
    if (isMobileMenuOpen) {
        closeMobileMenu();
    } else {
        if (drawer) {
            drawer.classList.remove('hidden');
            // Force reflow for transitions
            drawer.offsetHeight;
            drawer.classList.add('open');
        }
        if (toggleBtn) toggleBtn.setAttribute('aria-expanded', 'true');
        isMobileMenuOpen = true;
        
        // Trap Focus Setup
        setTimeout(() => {
            if (drawer) {
                headerFocusTrapElements = Array.from(drawer.querySelectorAll('a, button, input'));
                if (headerFocusTrapElements.length > 0) {
                    headerFocusTrapElements[0].focus();
                }
            }
        }, 50);
        
        document.addEventListener('keydown', handleMobileMenuKeydown);
    }
}

function closeMobileMenu() {
    const drawer = document.getElementById('mobile-nav-drawer');
    const toggleBtn = document.getElementById('menu-toggle-btn');
    
    if (drawer) {
        drawer.classList.remove('open');
        setTimeout(() => {
            if (!isMobileMenuOpen) {
                drawer.classList.add('hidden');
            }
        }, 300); // match transition duration
    }
    if (toggleBtn) {
        toggleBtn.setAttribute('aria-expanded', 'false');
        toggleBtn.focus();
    }
    isMobileMenuOpen = false;
    
    document.removeEventListener('keydown', handleMobileMenuKeydown);
}

function handleMobileMenuKeydown(e) {
    if (!isMobileMenuOpen) return;
    
    // ESC closes menu
    if (e.key === 'Escape') {
        closeMobileMenu();
        return;
    }
    
    // Focus trapping
    if (e.key === 'Tab') {
        if (headerFocusTrapElements.length === 0) return;
        const firstEl = headerFocusTrapElements[0];
        const lastEl = headerFocusTrapElements[headerFocusTrapElements.length - 1];
        
        if (e.shiftKey) { // Back tab
            if (document.activeElement === firstEl) {
                lastEl.focus();
                e.preventDefault();
            }
        } else { // Standard Tab
            if (document.activeElement === lastEl) {
                firstEl.focus();
                e.preventDefault();
            }
        }
    }
}

// Adapt header UI based on active view
function updateHeaderForView(viewName) {
    const desktopNav = document.getElementById('header-nav-desktop');
    const landingCTA = document.getElementById('landing-cta-btn');
    const chatActions = document.getElementById('chat-header-actions');
    const menuToggle = document.getElementById('menu-toggle-btn');
    
    if (viewName === 'chat') {
        if (desktopNav) desktopNav.classList.add('hidden');
        if (landingCTA) landingCTA.classList.add('hidden');
        if (menuToggle) menuToggle.classList.add('hidden'); // Disable nav menu in chat view
        if (chatActions) chatActions.classList.remove('hidden');
    } else {
        if (desktopNav) desktopNav.classList.remove('hidden');
        if (landingCTA) landingCTA.classList.remove('hidden');
        if (menuToggle) menuToggle.classList.remove('hidden');
        if (chatActions) chatActions.classList.add('hidden');
    }
}

function setupHeaderEvents() {
    const menuToggle = document.getElementById('menu-toggle-btn');
    const menuClose = document.getElementById('menu-close-btn');
    
    if (menuToggle) menuToggle.addEventListener('click', toggleMobileMenu);
    if (menuClose) menuClose.addEventListener('click', closeMobileMenu);
    
    // Close overlay if clicking outside the drawer contents
    const mobileNavDrawer = document.getElementById('mobile-nav-drawer');
    if (mobileNavDrawer) {
        mobileNavDrawer.addEventListener('click', (e) => {
            if (e.target === mobileNavDrawer) {
                closeMobileMenu();
            }
        });
    }
    
    // Ensure viewport transitions hide the menu drawer if window is resized above mobile breakpoint
    window.addEventListener('resize', () => {
        if (window.innerWidth > 768 && isMobileMenuOpen) {
            closeMobileMenu();
        }
    });
}
