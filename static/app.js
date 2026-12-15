(function () {
  "use strict";

  const HEADER_FIELDS = [
    "document_type",
    "supplier_name",
    "supplier_tax_id",
    "invoice_number",
    "invoice_date",
    "due_date",
    "currency",
    "subtotal",
    "tax_total",
    "shipping_total",
    "total",
  ];

  const state = {
    documents: [],
    selectedDoc: null,
    draftFormData: null,
    isDirty: false,
    filter: "",
    selectionRequest: 0,
    activeTab: "audit",
    health: null,
  };

  const els = {
    providerSelect: document.getElementById("provider-select"),
    geminiPill: document.getElementById("gemini-status-pill"),
    uploadForm: document.getElementById("upload-form"),
    fileInput: document.getElementById("file-input"),
    fileLabelText: document.getElementById("file-label-text"),
    uploadBtn: document.getElementById("upload-btn"),
    demoBtnGroup: document.getElementById("demo-sample-buttons"),
    toast: document.getElementById("toast-banner"),
    docCount: document.getElementById("doc-count"),
    statusFilter: document.getElementById("status-filter"),
    docList: document.getElementById("document-list"),
    previewMeta: document.getElementById("preview-meta"),
    previewContainer: document.getElementById("preview-container"),
    techMeta: document.getElementById("doc-technical-meta"),
    selectedSubtitle: document.getElementById("selected-doc-subtitle"),
    selectedBadges: document.getElementById("selected-status-badges"),
    workflowActions: document.getElementById("workflow-actions"),
    btnExtract: document.getElementById("btn-extract"),
    btnRecover: document.getElementById("btn-recover"),
    btnSaveReview: document.getElementById("btn-save-review"),
    btnApprove: document.getElementById("btn-approve"),
    btnExport: document.getElementById("btn-export"),
    btnReject: document.getElementById("btn-reject"),
    dirtyBanner: document.getElementById("dirty-banner"),
    issuesPanel: document.getElementById("issues-panel"),
    reviewFormWrap: document.getElementById("review-form-wrap"),
    confirmWrap: document.getElementById("confirm-wrap"),
    confirmCheckbox: document.getElementById("confirm-source-checkbox"),
    actionReason: document.getElementById("action-reason"),
    btnAddLine: document.getElementById("btn-add-line"),
    lineItemsTbody: document.getElementById("line-items-tbody"),
    evidenceList: document.getElementById("evidence-list"),
    auditContent: document.getElementById("audit-content"),
    originalContent: document.getElementById("original-content"),
    erpContent: document.getElementById("erp-content"),
    btnRefreshErp: document.getElementById("btn-refresh-erp"),
    reportSelect: document.getElementById("report-select"),
    btnRefreshReports: document.getElementById("btn-refresh-reports"),
    reportsContent: document.getElementById("reports-content"),
  };

  function escapeHtml(value) {
    if (value === null || value === undefined) return "";
    return String(value)
      .replaceAll("&", "&amp;")
      .replaceAll("<", "&lt;")
      .replaceAll(">", "&gt;")
      .replaceAll('"', "&quot;")
      .replaceAll("'", "&#039;");
  }

  function showToast(message, kind) {
    els.toast.textContent = message;
    els.toast.className = "toast toast-" + (kind || "info");
  }

  async function apiJson(url, options) {
    const res = await fetch(url, options);
    const text = await res.text();
    let payload = {};
    try {
      payload = text ? JSON.parse(text) : {};
    } catch (_err) {
      payload = { detail: text || "Invalid response" };
    }
    if (!res.ok) {
      const codePrefix = payload.code ? "[" + payload.code + "] " : "";
      const err = new Error(codePrefix + (payload.detail || "HTTP " + res.status));
      err.status = res.status;
      err.payload = payload;
      throw err;
    }
    return payload;
  }

  function statusPillClass(status) {
    if (status === "approved" || status === "exported") return "pill-ok";
    if (status === "needs_review" || status === "processing") return "pill-warn";
    if (status === "failed" || status === "rejected") return "pill-error";
    return "pill-info";
  }

  function cloneData(data) {
    return data ? JSON.parse(JSON.stringify(data)) : null;
  }

  function readFormIntoDraft() {
    if (!state.draftFormData) return null;
    const next = cloneData(state.draftFormData);
    HEADER_FIELDS.forEach((field) => {
      const input = els.reviewFormWrap.querySelector('[data-field="' + field + '"]');
      if (!input) return;
      const trimmed = input.value.trim();
      next[field] = trimmed === "" ? null : input.value;
    });
    const rows = Array.from(els.lineItemsTbody.querySelectorAll("tr"));
    next.line_items = rows.map((tr) => {
      const getVal = (name) => {
        const input = tr.querySelector('[data-line-field="' + name + '"]');
        if (!input) return null;
        const val = input.value;
        return val.trim() === "" ? null : val;
      };
      return {
        description: getVal("description"),
        quantity: getVal("quantity"),
        unit_price: getVal("unit_price"),
        line_discount: getVal("line_discount"),
        line_total: getVal("line_total"),
      };
    });
    els.evidenceList.querySelectorAll("input").forEach((input, index) => {
      next.evidence[index].page = input.valueAsNumber;
    });
    return next;
  }

  function deepEqual(a, b) {
    if (a === b) return true;
    if (a === null || b === null || typeof a !== typeof b) return false;
    if (Array.isArray(a)) {
      if (!Array.isArray(b) || a.length !== b.length) return false;
      for (let i = 0; i < a.length; i += 1) {
        if (!deepEqual(a[i], b[i])) return false;
      }
      return true;
    }
    if (typeof a === "object") {
      const keysA = Object.keys(a);
      const keysB = Object.keys(b);
      if (keysA.length !== keysB.length) return false;
      return keysA.every((k) => Object.prototype.hasOwnProperty.call(b, k) && deepEqual(a[k], b[k]));
    }
    return false;
  }

  function recomputeDirty() {
    if (!state.selectedDoc || !state.selectedDoc.current_data) {
      state.isDirty = false;
    } else {
      const currentForm = readFormIntoDraft();
      state.isDirty = !deepEqual(currentForm, state.selectedDoc.current_data);
    }
    updateActionStates();
  }

  function updateActionStates() {
    const doc = state.selectedDoc;
    if (!doc) {
      els.workflowActions.classList.add("hidden");
      els.dirtyBanner.classList.add("hidden");
      return;
    }
    els.workflowActions.classList.remove("hidden");

    const st = doc.status;
    const canExtract = st === "uploaded" || st === "failed";
    const isProcessing = st === "processing";
    const canReview = st === "needs_review";
    const canReject = st === "uploaded" || st === "needs_review" || st === "failed";
    const canExport = st === "approved" || st === "exported";

    els.btnExtract.classList.toggle("hidden", !canExtract);
    els.btnExtract.textContent = st === "failed" ? "Retry Extraction" : "Extract with AI";
    els.btnRecover.classList.toggle("hidden", !isProcessing);
    els.btnSaveReview.classList.toggle("hidden", !canReview);
    els.btnApprove.classList.toggle("hidden", !canReview);
    els.btnReject.classList.toggle("hidden", !canReject);
    els.btnExport.classList.toggle("hidden", !canExport);
    els.btnExport.textContent =
      st === "exported" ? "Re-export (Replay ERP Draft)" : "Export ERP Draft";

    const hasBlockingErrors = Number(doc.blocking_error_count || 0) > 0;
    const confirmed = els.confirmCheckbox.checked;

    els.dirtyBanner.classList.toggle("hidden", !(canReview && state.isDirty));
    els.btnSaveReview.disabled = !canReview;
    els.btnApprove.disabled = !canReview || state.isDirty || hasBlockingErrors || !confirmed;

    const editableInputs = els.reviewFormWrap.querySelectorAll("input, button");
    editableInputs.forEach((node) => {
      if (node.id === "action-reason") {
        node.disabled = !(canReview || canReject || isProcessing);
      } else if (node.id === "confirm-source-checkbox") {
        node.disabled = !canReview;
      } else {
        node.disabled = !canReview;
      }
    });
  }

  function renderDocumentList() {
    const docs = state.documents;
    els.docCount.textContent = String(docs.length);
    if (docs.length === 0) {
      els.docList.innerHTML = '<div class="empty-state">No documents yet.</div>';
      return;
    }
    els.docList.innerHTML = docs
      .map((doc) => {
        const active = state.selectedDoc && state.selectedDoc.id === doc.id ? " active" : "";
        const inv = doc.current_data && doc.current_data.invoice_number
          ? doc.current_data.invoice_number
          : "Not extracted";
        const total = doc.current_data && doc.current_data.total
          ? doc.current_data.total + " " + (doc.current_data.currency || "")
          : "";
        return (
          '<div class="doc-item' +
          active +
          '" data-doc-id="' +
          escapeHtml(doc.id) +
          '">' +
          '<div class="doc-item-top">' +
          '<span class="doc-name">' +
          escapeHtml(doc.filename) +
          "</span>" +
          '<span class="pill ' +
          statusPillClass(doc.status) +
          '">' +
          escapeHtml(doc.status) +
          "</span>" +
          "</div>" +
          '<div class="doc-sub">' +
          "<span>" +
          escapeHtml(inv) +
          (total ? " • " + escapeHtml(total) : "") +
          "</span>" +
          "<span>rev " +
          escapeHtml(doc.revision) +
          (doc.blocking_error_count
            ? " • " + doc.blocking_error_count + (doc.blocking_error_count === 1 ? " error" : " errors")
            : "") +
          "</span>" +
          "</div>" +
          "</div>"
        );
      })
      .join("");
  }

  function renderPreview(doc) {
    if (!doc) {
      els.previewMeta.textContent = "No document selected";
      els.previewContainer.innerHTML =
        '<div class="empty-state">Select or upload an invoice to view the original file.</div>';
      els.techMeta.classList.add("hidden");
      return;
    }

    const kb = (doc.byte_size / 1024).toFixed(1);
    els.previewMeta.textContent =
      doc.mime_type + " • " + doc.page_count + (doc.page_count === 1 ? " page" : " pages") + " • " + kb + " KiB";
    const fileUrl = "/api/documents/" + encodeURIComponent(doc.id) + "/file?rev=" + doc.revision;
    if (doc.mime_type === "application/pdf") {
      els.previewContainer.innerHTML =
        '<iframe class="preview-pdf" src="' +
        escapeHtml(fileUrl) +
        '" title="PDF Preview"></iframe>';
    } else {
      els.previewContainer.innerHTML =
        '<img class="preview-image" src="' +
        escapeHtml(fileUrl) +
        '" alt="' +
        escapeHtml(doc.filename) +
        '">';
    }

    els.techMeta.classList.remove("hidden");
    els.techMeta.textContent =
      "ID: " +
      doc.id +
      " | SHA-256: " +
      doc.sha256 +
      (doc.business_key ? " | Business Key: " + doc.business_key : "");
  }

  function renderIssues(doc) {
    if (!doc || !doc.issues || doc.issues.length === 0) {
      if (doc && doc.current_data) {
        els.issuesPanel.classList.remove("hidden");
        els.issuesPanel.innerHTML =
          '<div class="issue-row" style="background:var(--ok-bg);border:1px solid var(--ok-border);color:#14532d;">' +
          "<span>No arithmetic or business-rule errors detected. Direct comparison with the source document is still required.</span>" +
          "</div>";
      } else {
        els.issuesPanel.classList.add("hidden");
        els.issuesPanel.innerHTML = "";
      }
      return;
    }
    els.issuesPanel.classList.remove("hidden");
    els.issuesPanel.innerHTML = doc.issues
      .map((issue) => {
        const cls = issue.severity === "error" ? "issue-error" : "issue-warning";
        const label = issue.severity === "error" ? "BLOCKING" : "WARNING";
        return (
          '<div class="issue-row ' +
          cls +
          '">' +
          "<span><strong>" +
          label +
          ":</strong> " +
          escapeHtml(issue.message) +
          "</span>" +
          '<span class="issue-field">' +
          escapeHtml(issue.field) +
          "</span>" +
          "</div>"
        );
      })
      .join("");
  }

  function renderLineItems(lineItems) {
    els.lineItemsTbody.innerHTML = "";
    (lineItems || []).forEach((item, index) => {
      const tr = document.createElement("tr");
      tr.innerHTML =
        "<td>" +
        (index + 1) +
        "</td>" +
        '<td><input data-line-field="description" type="text" value="' +
        escapeHtml(item.description ?? "") +
        '"></td>' +
        '<td><input data-line-field="quantity" type="text" value="' +
        escapeHtml(item.quantity ?? "") +
        '"></td>' +
        '<td><input data-line-field="unit_price" type="text" value="' +
        escapeHtml(item.unit_price ?? "") +
        '"></td>' +
        '<td><input data-line-field="line_discount" type="text" placeholder="null" value="' +
        escapeHtml(item.line_discount ?? "") +
        '"></td>' +
        '<td><input data-line-field="line_total" type="text" value="' +
        escapeHtml(item.line_total ?? "") +
        '"></td>' +
        '<td><button type="button" class="btn btn-sm btn-ghost btn-remove-line">Remove</button></td>';
      tr.querySelectorAll("input").forEach((inp) => {
        inp.addEventListener("input", recomputeDirty);
      });
      tr.querySelector(".btn-remove-line").addEventListener("click", () => {
        tr.remove();
        Array.from(els.lineItemsTbody.querySelectorAll("tr")).forEach((row, i) => {
          row.firstElementChild.textContent = String(i + 1);
        });
        recomputeDirty();
      });
      els.lineItemsTbody.appendChild(tr);
    });
  }

  function renderReviewForm(doc, draft = doc?.current_data) {
    els.actionReason.value = "";
    els.confirmCheckbox.checked = false;
    if (!doc) {
      els.selectedSubtitle.textContent = "Select a document from the list on the left";
      els.selectedBadges.innerHTML = "";
      els.reviewFormWrap.classList.add("hidden");
      els.issuesPanel.classList.add("hidden");
      state.draftFormData = null;
      state.isDirty = false;
      updateActionStates();
      return;
    }

    els.selectedSubtitle.textContent =
      doc.filename + " • revision " + doc.revision + (doc.approved_by ? " • approved by " + doc.approved_by : "");
    els.selectedBadges.innerHTML =
      '<span class="pill ' +
      statusPillClass(doc.status) +
      '">' +
      escapeHtml(doc.status) +
      "</span>" +
      '<span class="pill pill-muted">rev ' +
      escapeHtml(doc.revision) +
      "</span>";

    renderIssues(doc);

    if (!doc.current_data) {
      els.reviewFormWrap.classList.remove("hidden");
      HEADER_FIELDS.forEach((f) => {
        const input = els.reviewFormWrap.querySelector('[data-field="' + f + '"]');
        if (input) input.value = "";
      });
      els.lineItemsTbody.innerHTML = "";
      els.evidenceList.innerHTML = "<li>No data extracted yet.</li>";
      state.draftFormData = null;
      state.isDirty = false;
      updateActionStates();
      return;
    }

    els.reviewFormWrap.classList.remove("hidden");
    state.draftFormData = cloneData(draft);
    state.isDirty = !deepEqual(draft, doc.current_data);

    HEADER_FIELDS.forEach((field) => {
      const input = els.reviewFormWrap.querySelector('[data-field="' + field + '"]');
      if (input) {
        const val = draft[field];
        input.value = val === null || val === undefined ? "" : String(val);
      }
    });

    renderLineItems(draft.line_items);

    const evList = draft.evidence;
    if (evList.length === 0) {
      els.evidenceList.innerHTML = "<li>No evidence entries.</li>";
    } else {
      els.evidenceList.innerHTML = evList
        .map(
          (ev, index) => `
            <li>
              <label>Page
                <input type="number" required min="1" max="${doc.page_count}" step="1"
                  aria-label="Evidence page ${index + 1} for ${escapeHtml(ev.field)}"
                  value="${escapeHtml(ev.page)}">
                / ${doc.page_count}
              </label>
              <span><strong>${escapeHtml(ev.field)}</strong> “${escapeHtml(ev.quote)}”</span>
            </li>`
        )
        .join("");
    }

    updateActionStates();
  }

  function renderInspectorTabs(doc) {
    if (!doc) {
      els.auditContent.innerHTML = '<div class="empty-state">No audit records yet.</div>';
      els.originalContent.innerHTML = '<div class="empty-state">No extraction runs yet.</div>';
    } else {
      const audits = doc.audit_log || [];
      if (audits.length === 0) {
        els.auditContent.innerHTML = '<div class="empty-state">No audit entries recorded.</div>';
      } else {
        els.auditContent.innerHTML =
          '<table class="data-table"><thead><tr><th>Rev</th><th>Event</th><th>Actor</th><th>Reason</th><th>Timestamp</th><th>Details</th></tr></thead><tbody>' +
          audits
            .map((a) => {
              const diffText =
                a.before || a.after
                  ? "<details><summary>Before / After</summary><pre class=\"code-block\">" +
                    escapeHtml(JSON.stringify({ before: a.before, after: a.after }, null, 2)) +
                    "</pre></details>"
                  : "—";
              return (
                "<tr><td>" +
                escapeHtml(a.revision) +
                "</td><td><code>" +
                escapeHtml(a.event) +
                "</code></td><td>" +
                escapeHtml(a.actor) +
                "</td><td>" +
                escapeHtml(a.reason || "—") +
                "</td><td>" +
                escapeHtml(a.created_at) +
                "</td><td>" +
                diffText +
                "</td></tr>"
              );
            })
            .join("") +
          "</tbody></table>";
      }

      const runs = doc.extraction_runs || [];
      const origHtml = doc.original_data
        ? '<pre class="code-block">' +
          escapeHtml(JSON.stringify(doc.original_data, null, 2)) +
          "</pre>"
        : '<div class="empty-state">No original_data yet.</div>';
      const runsHtml =
        runs.length === 0
          ? '<div class="empty-state">No extraction_runs yet.</div>'
          : '<table class="data-table"><thead><tr><th>Provider / Model</th><th>Status</th><th>Attempts</th><th>Latency</th><th>Tokens (in/out)</th><th>Error</th></tr></thead><tbody>' +
            runs
              .map(
                (r) =>
                  "<tr><td>" +
                  escapeHtml(r.provider) +
                  " / " +
                  escapeHtml(r.model || "—") +
                  "<br><span class=\"meta-text\">" +
                  escapeHtml(r.prompt_version || "") +
                  "</span></td><td>" +
                  escapeHtml(r.status) +
                  "</td><td>" +
                  escapeHtml(r.attempts) +
                  "</td><td>" +
                  (r.latency_ms !== null ? escapeHtml(r.latency_ms) + " ms" : "—") +
                  "</td><td>" +
                  escapeHtml(r.input_tokens ?? "—") +
                  " / " +
                  escapeHtml(r.output_tokens ?? "—") +
                  "</td><td>" +
                  escapeHtml(r.error_code ? r.error_code + ": " + r.error_message : "—") +
                  "</td></tr>"
              )
              .join("") +
            "</tbody></table>";

      els.originalContent.innerHTML =
        '<div class="split-json"><div><h4>original_data (raw AI — preserved on edits)</h4>' +
        origHtml +
        "</div><div><h4>extraction_runs History</h4>" +
        runsHtml +
        "</div></div>";
    }
  }

  async function refreshErpDrafts() {
    try {
      const res = await apiJson("/api/erp-drafts");
      const drafts = res.erp_drafts || [];
      const currentDraft = state.selectedDoc ? state.selectedDoc.erp_draft : null;
      let html = "";
      if (currentDraft) {
        html +=
          "<h4>Draft for selected document: <code>" +
          escapeHtml(currentDraft.id) +
          '</code></h4><pre class="code-block">' +
          escapeHtml(JSON.stringify(currentDraft, null, 2)) +
          "</pre>";
      }
      if (drafts.length === 0) {
        html += '<div class="empty-state">No ERP drafts created yet.</div>';
      } else {
        html +=
          "<h4>All Local ERP Drafts (" +
          drafts.length +
          ')</h4><table class="data-table"><thead><tr><th>Draft ID</th><th>Document ID</th><th>Business Key</th><th>Export Rev</th><th>Created At</th></tr></thead><tbody>' +
          drafts
            .map(
              (d) =>
                "<tr><td><code>" +
                escapeHtml(d.id) +
                "</code></td><td><code>" +
                escapeHtml(d.document_id) +
                "</code></td><td><code>" +
                escapeHtml(d.business_key) +
                "</code></td><td>" +
                escapeHtml(d.export_revision) +
                "</td><td>" +
                escapeHtml(d.created_at) +
                "</td></tr>"
            )
            .join("") +
          "</tbody></table>";
      }
      els.erpContent.innerHTML = html;
    } catch (err) {
      els.erpContent.innerHTML = '<div class="empty-state">' + escapeHtml(err.message) + "</div>";
    }
  }

  async function refreshReportsList() {
    try {
      const res = await apiJson("/api/reports");
      const reports = res.reports || [];
      els.reportSelect.innerHTML =
        '<option value="">-- Select a JSON report file --</option>' +
        reports
          .map(
            (r) =>
              '<option value="' +
              escapeHtml(r.name) +
              '">' +
              escapeHtml(r.name) +
              " (" +
              escapeHtml(r.size) +
              " bytes)</option>"
          )
          .join("");
      const preferred = reports.find((r) => r.name.includes("evaluation")) || reports[0];
      if (preferred) {
        els.reportSelect.value = preferred.name;
        await loadReportDetail(preferred.name);
      }
    } catch (err) {
      els.reportsContent.innerHTML = '<div class="empty-state">' + escapeHtml(err.message) + "</div>";
    }
  }

  function renderGeminiSummary(data) {
    const metrics = data.metrics;
    const usage = metrics.usage_totals;
    if (data.provider !== "gemini" || data.is_simulated || !usage) return "";
    const latency = metrics.latency_ms;
    const cost = metrics.cost;
    const failures = Object.entries(metrics.extraction_errors || {})
      .map(([code, count]) => escapeHtml(code) + " × " + escapeHtml(count));
    const incomplete = metrics.missing_predictions > 0
      ? `<div class="alert alert-warning">Partial result. ${escapeHtml(metrics.missing_predictions)}
          document(s) not yet run. Rates below use the full ${escapeHtml(data.split)} split as denominator.</div>`
      : "";
    const details = [
      ["Prompt version", data.prompt_version],
      ["Passed business rules", metrics.business_valid_count + "/" + metrics.total_documents],
      ["Total API attempts", usage.total_attempts],
      ["Retries", usage.retries],
      ["Input tokens", usage.input_tokens],
      ["Output tokens", usage.output_tokens],
      ["Thinking tokens", usage.thinking_tokens],
      ["Attempts missing token usage", usage.attempts_without_full_usage],
      ["Latency p50 / p95 (ms)", latency?.p50 != null ? latency.p50 + " / " + latency.p95 : null],
      ["Estimated run cost (USD)", cost?.estimated?.total ?? "Insufficient usage data"],
      ["Estimated cost / invoice (USD)", cost?.estimated?.per_invoice],
      ["Billed cost (USD)", cost?.billed?.total ?? "Not reconciled"],
    ];
    const cards = details.filter(([, value]) => value != null).map(([label, value]) =>
      `<div class="metric-card"><div class="metric-label">${label}</div>
       <div class="metric-value">${escapeHtml(value)}</div></div>`
    );
    const missed = metrics.business_valid_but_incorrect || [];
    return `<h3 class="section-title">${escapeHtml(data.model || data.requested_model)} · ${escapeHtml(data.dataset_version)}</h3>
      <div class="metrics-grid">${cards.join("")}</div>
      ${failures.length ? "<p>Extraction errors: " + failures.join(", ") + ".</p>" : ""}
      ${missed.length ? '<p>Passed business validation but mismatched gold labels: ' + escapeHtml(missed.join(", ")) + '</p>' : ""}
      ${incomplete}`;
  }

  async function loadReportDetail(name) {
    if (!name) {
      els.reportsContent.innerHTML =
        '<div class="empty-state">Select a JSON report file from the reports/ directory.</div>';
      return;
    }
    try {
      const data = await apiJson("/api/reports/" + encodeURIComponent(name));
      if (data.metrics) {
        const m = data.metrics;
        const banner = data.is_simulated
          ? '<div class="alert alert-warning" style="margin:0 0 12px;">SIMULATED REPORT (Fixture): verifies scorer and intentional defects — NOT real Gemini model accuracy.</div>'
          : "";
        const fieldRows = Object.entries(m.field_accuracy || {})
          .map(
            ([field, stats]) =>
              "<tr><td><code>" +
              escapeHtml(field) +
              "</code></td><td>" +
              escapeHtml(stats.correct) +
              " / " +
              escapeHtml(stats.total) +
              "</td><td>" +
              ((stats.accuracy || 0) * 100).toFixed(1) +
              "%</td></tr>"
          )
          .join("");
        els.reportsContent.innerHTML =
          banner + renderGeminiSummary(data) +
          '<div class="metrics-grid">' +
          '<div class="metric-card"><div class="metric-label">Split / Denominator</div><div class="metric-value">' +
          escapeHtml(data.split) +
          " (" +
          escapeHtml(m.total_documents) +
          " files)</div></div>" +
          '<div class="metric-card"><div class="metric-label">Schema Pass Rate</div><div class="metric-value">' +
          escapeHtml(m.schema_pass_count) +
          "/" +
          escapeHtml(m.total_documents) +
          "</div></div>" +
          '<div class="metric-card"><div class="metric-label">Critical Header Correct</div><div class="metric-value">' +
          escapeHtml(m.critical_header_all_correct.count) +
          "/" +
          escapeHtml(m.critical_header_all_correct.total) +
          "</div></div>" +
          '<div class="metric-card"><div class="metric-label">All Scored Fields Correct</div><div class="metric-value">' +
          escapeHtml(m.all_scored_fields_correct.count) +
          "/" +
          escapeHtml(m.all_scored_fields_correct.total) +
          "</div></div>" +
          '<div class="metric-card"><div class="metric-label">Line-Cell Accuracy</div><div class="metric-value">' +
          ((m.line_cell_accuracy.accuracy || 0) * 100).toFixed(1) +
          "%</div></div>" +
          '<div class="metric-card"><div class="metric-label">Null Hallucinations</div><div class="metric-value">' +
          escapeHtml(m.null_hallucination.hallucinations) +
          " / " +
          escapeHtml(m.null_hallucination.opportunities) +
          "</div></div>" +
          "</div>" +
          '<table class="data-table"><thead><tr><th>Field</th><th>Correct / Total</th><th>Accuracy</th></tr></thead><tbody>' +
          fieldRows +
          "</tbody></table>" +
          '<details style="margin-top:12px;"><summary>Detailed JSON</summary><pre class="code-block">' +
          escapeHtml(JSON.stringify(data, null, 2)) +
          "</pre></details>";
      } else {
        els.reportsContent.innerHTML =
          '<pre class="code-block">' + escapeHtml(JSON.stringify(data, null, 2)) + "</pre>";
      }
    } catch (err) {
      els.reportsContent.innerHTML = '<div class="empty-state">' + escapeHtml(err.message) + "</div>";
    }
  }

  function showDocument(doc, draft) {
    state.selectedDoc = doc;
    if (doc) {
      state.documents = state.documents.map((item) => item.id === doc.id ? doc : item);
    }
    renderDocumentList();
    renderPreview(doc);
    renderReviewForm(doc, draft);
    renderInspectorTabs(doc);
    refreshErpDrafts();
  }

  function confirmDiscard() {
    return !state.isDirty || window.confirm("Discard unsaved edits? Click Cancel to keep editing.");
  }

  async function refreshDocuments(selectDocId) {
    const request = ++state.selectionRequest;
    const filter = els.statusFilter.value;
    const url = filter
      ? "/api/documents?status=" + encodeURIComponent(filter)
      : "/api/documents";
    const res = await apiJson(url);
    if (request !== state.selectionRequest) return;
    const documents = res.documents;
    const desiredId = selectDocId || state.selectedDoc?.id;
    const target = documents.find((doc) => doc.id === desiredId) || documents[0];
    if (state.isDirty && target?.id === state.selectedDoc.id) {
      state.filter = filter;
      state.documents = documents;
      renderDocumentList();
      return;
    }
    await selectDocument(target?.id, { documents, filter, request });
  }

  async function selectDocument(docId, {
    documents = state.documents,
    filter = state.filter,
    request = ++state.selectionRequest,
  } = {}) {
    try {
      const res = docId ? await apiJson("/api/documents/" + encodeURIComponent(docId)) : null;
      if (request !== state.selectionRequest) return;
      if (!confirmDiscard()) {
        els.statusFilter.value = state.filter;
        return;
      }
      state.filter = filter;
      els.statusFilter.value = filter;
      state.documents = documents;
      showDocument(res?.document || null);
    } catch (err) {
      if (request !== state.selectionRequest) return;
      els.statusFilter.value = state.filter;
      showToast(err.message, "error");
    }
  }

  async function compareReview(doc, edited, reason) {
    const res = await apiJson("/api/documents/" + encodeURIComponent(doc.id));
    if (state.selectedDoc !== doc) return;
    const latest = res.document;
    const canEdit = latest.status === "needs_review";
    const dialog = document.getElementById("review-conflict");
    const rows = document.getElementById("conflict-fields");
    document.getElementById("conflict-title").textContent =
      "Document changed from revision " + doc.revision + " to " + latest.revision;
    document.getElementById("conflict-hint").textContent = canEdit
      ? "Select the edits you want to keep. Unchecked items will use the server values. Line items and evidence apply as full lists."
      : "Document moved to " + latest.status + ". You can inspect the differences or open the latest revision.";
    document.getElementById("apply-comparison").textContent =
      canEdit ? "Apply to Form" : "Open Latest";
    rows.replaceChildren();
    for (const [field, local] of Object.entries(edited)) {
      const remote = latest.current_data[field];
      if (deepEqual(remote, local)) continue;
      const base = doc.current_data[field];
      const row = rows.insertRow();
      row.insertCell().textContent = field;
      for (const value of [remote, local]) {
        row.insertCell().textContent = Array.isArray(value) ? JSON.stringify(value, null, 2) : value ?? "Empty";
      }
      const choice = row.insertCell();
      if (canEdit && !deepEqual(local, base)) {
        const input = document.createElement("input");
        input.type = "checkbox";
        input.value = field;
        input.checked = deepEqual(remote, base);
        input.setAttribute("aria-label", "Keep edit for " + field);
        choice.appendChild(input);
      }
    }
    dialog.returnValue = "";
    dialog.onclose = () => {
      if (dialog.returnValue !== "apply" || state.selectedDoc !== doc) return;
      const draft = cloneData(latest.current_data);
      rows.querySelectorAll("input:checked").forEach((input) => {
        draft[input.value] = edited[input.value];
      });
      showDocument(latest, draft);
      if (state.isDirty) els.actionReason.value = reason;
      showToast(state.isDirty ? "Review the form and save your changes." : "Opened the latest revision.", "info");
    };
    dialog.showModal();
  }

  async function loadHealthAndSamples() {
    try {
      const health = await apiJson("/api/health");
      state.health = health;
      els.providerSelect.value = health.default_provider || "fixture";
      if (health.gemini_configured) {
        els.geminiPill.textContent = "Gemini ready (" + health.gemini_model + ")";
        els.geminiPill.className = "pill pill-ok";
      } else {
        els.geminiPill.textContent = "GEMINI_API_KEY / GEMINI_MODEL not configured";
        els.geminiPill.className = "pill pill-muted";
      }
    } catch (_err) {
      els.geminiPill.textContent = "Offline";
    }

    try {
      const res = await apiJson("/api/demo-samples");
      const samples = res.samples || [];
      els.demoBtnGroup.innerHTML = "";
      samples.forEach((sample) => {
        const btn = document.createElement("button");
        btn.type = "button";
        btn.className = "btn btn-sm btn-ghost";
        btn.textContent = sample.filename;
        btn.title = sample.note || sample.filename;
        btn.addEventListener("click", async () => {
          try {
            const fileRes = await fetch(sample.download_url);
            if (!fileRes.ok) throw new Error("Failed to download sample file " + sample.filename);
            const blob = await fileRes.blob();
            const form = new FormData();
            form.append("file", blob, sample.filename);
            const uploadRes = await apiJson("/api/documents", { method: "POST", body: form });
            if (uploadRes.duplicate) {
              showToast(
                "Duplicate SHA-256 upload (" +
                  sample.filename +
                  "): returned existing document " +
                  uploadRes.document.id +
                  " (status: " +
                  uploadRes.document.status +
                  ").",
                "warning"
              );
            } else {
              showToast("Uploaded demo sample " + sample.filename + " successfully.", "success");
            }
            await refreshDocuments(uploadRes.document.id);
          } catch (err) {
            showToast(err.message, "error");
          }
        });
        els.demoBtnGroup.appendChild(btn);
      });
    } catch (_err) {
      els.demoBtnGroup.innerHTML = "";
    }
  }

  els.fileInput.addEventListener("change", () => {
    const file = els.fileInput.files && els.fileInput.files[0];
    els.fileLabelText.textContent = file
      ? file.name + " (" + (file.size / 1024).toFixed(1) + " KiB)"
      : "Choose invoice PDF / PNG / JPEG (max 10 MiB, 10 pages)";
  });

  els.uploadForm.addEventListener("submit", async (event) => {
    event.preventDefault();
    const file = els.fileInput.files && els.fileInput.files[0];
    if (!file) {
      showToast("Please select a PDF, PNG, or JPEG file before uploading.", "warning");
      return;
    }
    const form = new FormData();
    form.append("file", file, file.name);
    els.uploadBtn.disabled = true;
    try {
      const res = await apiJson("/api/documents", { method: "POST", body: form });
      if (res.duplicate) {
        showToast(
          "Duplicate SHA-256 upload: kept existing document " +
            res.document.id +
            " (status=" +
            res.document.status +
            ", rev=" +
            res.document.revision +
            ").",
          "warning"
        );
      } else {
        showToast("Uploaded document " + res.document.filename + ".", "success");
      }
      await refreshDocuments(res.document.id);
    } catch (err) {
      showToast(err.message, "error");
    } finally {
      els.uploadBtn.disabled = false;
    }
  });

  window.addEventListener("beforeunload", (event) => {
    if (state.isDirty) {
      event.preventDefault();
      event.returnValue = true;
    }
  });

  els.statusFilter.addEventListener("change", async () => {
    try {
      await refreshDocuments();
    } catch (err) {
      els.statusFilter.value = state.filter;
      showToast(err.message, "error");
    }
  });

  els.docList.addEventListener("click", (event) => {
    const item = event.target.closest(".doc-item");
    if (!item) return;
    const docId = item.getAttribute("data-doc-id");
    if (docId) selectDocument(docId);
  });

  els.reviewFormWrap.querySelectorAll("[data-field]").forEach((input) => {
    input.addEventListener("input", recomputeDirty);
  });

  els.confirmCheckbox.addEventListener("change", updateActionStates);
  els.evidenceList.addEventListener("input", recomputeDirty);

  els.btnAddLine.addEventListener("click", () => {
    if (!state.draftFormData) return;
    const current = readFormIntoDraft();
    current.line_items.push({
      description: "",
      quantity: "1",
      unit_price: "0.00",
      line_discount: null,
      line_total: "0.00",
    });
    state.draftFormData = current;
    renderLineItems(current.line_items);
    recomputeDirty();
  });

  els.btnExtract.addEventListener("click", async () => {
    const doc = state.selectedDoc;
    if (!doc) return;
    els.btnExtract.disabled = true;
    try {
      const res = await apiJson("/api/documents/" + encodeURIComponent(doc.id) + "/extract", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          expected_revision: doc.revision,
          provider: els.providerSelect.value,
        }),
      });
      const updated = res.document;
      if (updated.status === "failed") {
        showToast("Extraction failed. Inspect the Original AI Data & Runs tab for details.", "error");
      } else {
        showToast("Extraction completed (" + els.providerSelect.value + ") — awaiting review.", "info");
      }
      await refreshDocuments(updated.id);
    } catch (err) {
      showToast(err.message, "error");
      await refreshDocuments(doc.id);
    } finally {
      els.btnExtract.disabled = false;
    }
  });

  els.btnRecover.addEventListener("click", async () => {
    const doc = state.selectedDoc;
    if (!doc) return;
    const reason = els.actionReason.value.trim() || "Recover interrupted processing attempt";
    try {
      const res = await apiJson("/api/documents/" + encodeURIComponent(doc.id) + "/recover", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ expected_revision: doc.revision, reason }),
      });
      showToast("Moved document to failed status so extraction can be retried.", "warning");
      await refreshDocuments(res.document.id);
    } catch (err) {
      showToast(err.message, "error");
    }
  });

  els.btnSaveReview.addEventListener("click", async () => {
    const doc = state.selectedDoc;
    if (!doc) return;
    const invalidPage = els.evidenceList.querySelector("input:invalid");
    if (invalidPage) {
      showToast("Evidence page must be an integer between 1 and " + doc.page_count + ".", "warning");
      invalidPage.reportValidity();
      return;
    }
    const reason = els.actionReason.value.trim();
    if (!reason) {
      showToast("Please enter an edit reason before saving.", "warning");
      els.actionReason.focus();
      return;
    }
    const edited = readFormIntoDraft();
    els.reviewFormWrap.inert = true;
    els.workflowActions.inert = true;
    try {
      const res = await apiJson("/api/documents/" + encodeURIComponent(doc.id) + "/review", {
        method: "PATCH",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          expected_revision: doc.revision,
          reason,
          data: edited,
        }),
      });
      if (state.selectedDoc !== doc) return;
      showDocument(res.document);
      showToast(
        "Saved edits (rev " + res.document.revision + ") and re-ran business validation.",
        "success"
      );
    } catch (err) {
      showToast(err.message, "error");
      if (err.payload?.code === "revision_conflict") {
        try {
          await compareReview(doc, edited, reason);
        } catch (loadError) {
          showToast(loadError.message, "error");
        }
      }
    } finally {
      els.reviewFormWrap.inert = false;
      els.workflowActions.inert = false;
    }
  });

  els.btnApprove.addEventListener("click", async () => {
    const doc = state.selectedDoc;
    if (!doc) return;
    try {
      const res = await apiJson("/api/documents/" + encodeURIComponent(doc.id) + "/approve", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          expected_revision: doc.revision,
          confirmed: els.confirmCheckbox.checked,
          reason: els.actionReason.value.trim() || null,
        }),
      });
      if (state.selectedDoc !== doc) return;
      els.actionReason.value = "";
      showToast("Document approved (data locked & business key reserved).", "success");
      await refreshDocuments(res.document.id);
    } catch (err) {
      showToast(err.message, "error");
    }
  });

  els.btnExport.addEventListener("click", async () => {
    const doc = state.selectedDoc;
    if (!doc) return;
    try {
      const res = await apiJson("/api/documents/" + encodeURIComponent(doc.id) + "/export", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ expected_revision: doc.revision }),
      });
      const draftId = res.erp_draft ? res.erp_draft.id : "";
      if (res.replayed) {
        showToast(
          "Idempotent replay: returned existing ERP draft (" + draftId + "), no duplicate created.",
          "info"
        );
      } else {
        showToast("Created local ERP draft: " + draftId, "success");
      }
      await refreshDocuments(res.document.id);
    } catch (err) {
      showToast(err.message, "error");
    }
  });

  els.btnReject.addEventListener("click", async () => {
    const doc = state.selectedDoc;
    if (!doc) return;
    const reason = els.actionReason.value.trim();
    if (!reason) {
      showToast("Please enter a reason to reject this document.", "warning");
      els.actionReason.focus();
      return;
    }
    if (!confirmDiscard()) return;
    try {
      const res = await apiJson("/api/documents/" + encodeURIComponent(doc.id) + "/reject", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ expected_revision: doc.revision, reason }),
      });
      if (state.selectedDoc !== doc) return;
      showDocument(res.document);
      showToast("Document rejected.", "warning");
      await refreshDocuments(res.document.id);
    } catch (err) {
      showToast(err.message, "error");
    }
  });

  document.querySelectorAll(".tab-btn").forEach((btn) => {
    btn.addEventListener("click", () => {
      const tab = btn.getAttribute("data-tab");
      document.querySelectorAll(".tab-btn").forEach((b) => b.classList.remove("active"));
      document.querySelectorAll(".tab-content").forEach((c) => c.classList.remove("active"));
      btn.classList.add("active");
      const target = document.getElementById("tab-" + tab);
      if (target) target.classList.add("active");
      state.activeTab = tab;
    });
  });

  els.btnRefreshErp.addEventListener("click", refreshErpDrafts);
  els.btnRefreshReports.addEventListener("click", refreshReportsList);
  els.reportSelect.addEventListener("change", () => {
    loadReportDetail(els.reportSelect.value);
  });

  async function init() {
    await loadHealthAndSamples();
    await refreshDocuments();
    await refreshErpDrafts();
    await refreshReportsList();
  }

  init();
})();
