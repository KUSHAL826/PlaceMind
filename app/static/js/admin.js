/** PlaceMind Admin Portal SPA — All 16 modules wired to live REST APIs. */
(() => {
  const PM = window.PlaceMind;

  const state = {
    user: null,
    college: null,
    section: "dashboard",
    filters: { batch_id: "", branch: "" },
    metadata: { batches: [], branches: [], companies: [], drives: [] },
    charts: {},
  };

  const SECTION_TITLES = {
    dashboard: "Dashboard",
    batches: "Batch Management",
    students: "Student Management",
    companies: "Company Management",
    jds: "Job Description Management",
    drives: "Placement Drives",
    applications: "Applications",
    ai_screening: "AI Resume Screening (LangGraph)",
    shortlisting: "Candidate Shortlisting",
    rounds: "Rounds & Scheduling",
    documents: "Documents & Resources",
    offers: "Student Selection & Offers",
    analytics: "Placement Analytics",
    notifications: "Notifications & Announcements",
    audit_logs: "Audit Logs",
    settings: "Institution Settings",
  };

  const DEFAULT_BRANCHES = Array.isArray(window.PLACEMIND_BRANCHES)
    ? window.PLACEMIND_BRANCHES
    : ["CSE", "ECE", "AIML", "CSBS", "EEE", "CIVIL", "MECH"];

  const $ = (id) => document.getElementById(id);

  function getBranchOptions(extra = []) {
    const seen = new Set();
    const out = [];
    for (const b of [...DEFAULT_BRANCHES, ...(state.metadata.branches || []), ...extra]) {
      const norm = String(b || "").trim().toUpperCase();
      if (norm && !seen.has(norm)) {
        seen.add(norm);
        out.push(norm);
      }
    }
    return out;
  }

  async function init() {
    $("admin-login-form").addEventListener("submit", handleAdminLogin);
    $("admin-logout-btn").addEventListener("click", handleLogout);
    $("admin-menu-toggle").addEventListener("click", () => {
      $("admin-sidebar").classList.toggle("open");
    });
    $("global-batch-filter").addEventListener("change", (e) => {
      state.filters.batch_id = e.target.value;
      renderSection();
    });
    $("global-branch-filter").addEventListener("change", (e) => {
      state.filters.branch = e.target.value;
      renderSection();
    });
    $("global-refresh-btn").addEventListener("click", async () => {
      await loadGlobalFilters();
      await renderSection();
      PM.toast("Refreshed from database", "success");
    });

    document.querySelectorAll("#admin-nav .nav-item").forEach((btn) => {
      btn.addEventListener("click", () => {
        document.querySelectorAll("#admin-nav .nav-item").forEach((b) => b.classList.remove("active"));
        btn.classList.add("active");
        state.section = btn.dataset.section;
        $("admin-sidebar").classList.remove("open");
        renderSection();
      });
    });

    const me = await PM.request("/api/auth/me");
    if (me.authenticated && me.user?.role === "admin") {
      enterPortal(me.user, me.college);
    }
  }

  async function handleAdminLogin(e) {
    e.preventDefault();
    const errEl = $("admin-login-error");
    errEl.classList.add("hidden");
    const btn = $("admin-login-btn");
    btn.disabled = true;
    try {
      const res = await PM.request("/api/auth/admin/login", {
        method: "POST",
        body: {
          password: $("admin-password").value,
        },
      });
      enterPortal(res.user, res.college);
    } catch (err) {
      errEl.textContent = err.message;
      errEl.classList.remove("hidden");
    } finally {
      btn.disabled = false;
    }
  }

  async function handleLogout() {
    await PM.request("/api/auth/logout", { method: "POST" });
    state.user = null;
    $("admin-app-view").classList.add("hidden");
    $("admin-auth-view").classList.remove("hidden");
  }

  async function enterPortal(user, college) {
    state.user = user;
    state.college = college;
    $("admin-auth-view").classList.add("hidden");
    $("admin-app-view").classList.remove("hidden");
    $("admin-user-label").textContent = `${user.full_name} (${user.email})`;
    if (college) $("admin-college-name").textContent = college.name;
    await Promise.all([loadGlobalFilters(), renderSection()]);
  }

  async function loadGlobalFilters() {
    const data = await PM.request("/api/admin/filters");
    state.metadata = data;
    const batchSel = $("global-batch-filter");
    const curBatch = state.filters.batch_id;
    batchSel.innerHTML = `<option value="">All Batches</option>` +
      data.batches.map((b) => `<option value="${PM.escapeHtml(b.id)}">${PM.escapeHtml(b.name)} (${PM.escapeHtml(b.status)})</option>`).join("");
    batchSel.value = curBatch;

    const branchSel = $("global-branch-filter");
    const curBranch = state.filters.branch;
    const allBranches = getBranchOptions(data.branches || []);
    branchSel.innerHTML = `<option value="">All Branches</option>` +
      allBranches.map((br) => `<option value="${PM.escapeHtml(br)}">${PM.escapeHtml(br)}</option>`).join("");
    branchSel.value = curBranch;
  }

  function queryParams(extra = {}) {
    const p = new URLSearchParams();
    if (state.filters.batch_id) p.set("batch_id", state.filters.batch_id);
    if (state.filters.branch) p.set("branch", state.filters.branch);
    for (const [k, v] of Object.entries(extra)) {
      if (v !== undefined && v !== null && v !== "") p.set(k, v);
    }
    const qs = p.toString();
    return qs ? `?${qs}` : "";
  }

  function destroyCharts() {
    for (const c of Object.values(state.charts)) {
      try { c.destroy(); } catch (_) {}
    }
    state.charts = {};
  }

  async function renderSection() {
    destroyCharts();
    $("admin-section-title").textContent = SECTION_TITLES[state.section] || "Admin";
    const container = $("admin-content");
    container.innerHTML = `<div class="card">Loading ${PM.escapeHtml(SECTION_TITLES[state.section] || "")}...</div>`;

    try {
      const renderers = {
        dashboard: renderDashboard,
        batches: renderBatches,
        students: renderStudents,
        companies: renderCompanies,
        jds: renderJDs,
        drives: renderDrives,
        applications: renderApplications,
        ai_screening: renderAIScreening,
        shortlisting: renderShortlisting,
        rounds: renderRounds,
        documents: renderDocuments,
        offers: renderOffers,
        analytics: renderAnalytics,
        notifications: renderNotifications,
        audit_logs: renderAuditLogs,
        settings: renderSettings,
      };
      await (renderers[state.section] || renderDashboard)(container);
    } catch (err) {
      container.innerHTML = `<div class="alert alert-error">${PM.escapeHtml(err.message)}</div>`;
    }
  }

  // ==================== 1. DASHBOARD ====================
  async function renderDashboard(container) {
    const data = await PM.request(`/api/admin/dashboard${queryParams()}`);
    const s = data.analytics.summary;
    container.innerHTML = `
      <div class="kpi-grid">
        <div class="kpi-card"><div class="kpi-label">Registered Students</div><div class="kpi-value">${s.registered_students}</div></div>
        <div class="kpi-card"><div class="kpi-label">Total Applicants</div><div class="kpi-value">${s.applicants}</div></div>
        <div class="kpi-card"><div class="kpi-label">Shortlisted</div><div class="kpi-value">${s.shortlisted_students}</div></div>
        <div class="kpi-card"><div class="kpi-label">Selected (Distinct)</div><div class="kpi-value">${s.selected_students}</div></div>
        <div class="kpi-card"><div class="kpi-label">Placement %</div><div class="kpi-value">${s.placement_percentage}%</div></div>
        <div class="kpi-card"><div class="kpi-label">Highest CTC</div><div class="kpi-value">${s.highest_ctc_lpa} LPA</div></div>
        <div class="kpi-card"><div class="kpi-label">Average CTC</div><div class="kpi-value">${s.average_ctc_lpa} LPA</div></div>
        <div class="kpi-card"><div class="kpi-label">Active Companies</div><div class="kpi-value">${s.total_companies}</div></div>
      </div>

      <div class="grid-2">
        <div class="card">
          <div class="card-header"><h3 class="card-title">Batch-Wise Placement Overview</h3></div>
          <canvas id="dash-batch-chart" height="190"></canvas>
        </div>
        <div class="card">
          <div class="card-header"><h3 class="card-title">Recent Placement Drives</h3></div>
          ${data.recent_drives.length ? `
            <div class="table-wrap"><table>
              <thead><tr><th>Drive</th><th>Company</th><th>Batches</th><th>Status</th></tr></thead>
              <tbody>
                ${data.recent_drives.map((d) => `
                  <tr>
                    <td>${PM.escapeHtml(d.drive_name)}</td>
                    <td>${PM.escapeHtml(d.company_name)}</td>
                    <td>${PM.escapeHtml((d.batch_names || []).join(", "))}</td>
                    <td><span class="${PM.badgeClass(d.status)}">${PM.escapeHtml(d.status)}</span></td>
                  </tr>
                `).join("")}
              </tbody>
            </table></div>` : `<div class="empty-state">No placement drives created yet. Create a batch, company, JD, and drive to get started.</div>`}
        </div>
      </div>
    `;

    const bw = data.analytics.batch_wise || [];
    if (bw.length && window.Chart) {
      state.charts.dashBatch = new Chart($("dash-batch-chart"), {
        type: "bar",
        data: {
          labels: bw.map((b) => b.batch_name),
          datasets: [
            { label: "Total Students", data: bw.map((b) => b.total_students), backgroundColor: "#94a3b8" },
            { label: "Placed Students", data: bw.map((b) => b.placed_students), backgroundColor: "#2563eb" },
          ],
        },
        options: { responsive: true, scales: { y: { beginAtZero: true } } },
      });
    }
  }

  // ==================== 2. BATCH MANAGEMENT ====================
  async function renderBatches(container) {
    let search = "";
    let statusFilter = "";

    async function loadAndDraw() {
      const qs = new URLSearchParams();
      if (search) qs.set("search", search);
      if (statusFilter) qs.set("status", statusFilter);
      const { batches } = await PM.request(`/api/admin/batches?${qs.toString()}`);

      container.innerHTML = `
        <div class="card">
          <div class="card-header">
            <h3 class="card-title">Dynamic Academic Batches</h3>
            <button id="btn-create-batch" class="btn btn-primary">+ Create New Batch</button>
          </div>
          <div class="filter-bar">
            <input id="batch-search" type="search" placeholder="Search batch name or year..." value="${PM.escapeHtml(search)}" style="min-width:240px;">
            <select id="batch-status-filter">
              <option value="">All Statuses</option>
              <option value="active" ${statusFilter === "active" ? "selected" : ""}>Active</option>
              <option value="archived" ${statusFilter === "archived" ? "selected" : ""}>Archived</option>
            </select>
            <button id="batch-filter-go" class="btn btn-secondary btn-sm">Apply</button>
          </div>
          ${batches.length ? `
            <div class="table-wrap"><table>
              <thead><tr><th>Batch</th><th>Academic Year</th><th>Graduation Year</th><th>Students</th><th>Status</th><th>Actions</th></tr></thead>
              <tbody id="batch-tbody"></tbody>
            </table></div>
          ` : `<div class="empty-state">No batches found. Click <strong>Create New Batch</strong> to create your first dynamic batch (e.g. 2026-2027).</div>`}
        </div>
      `;

      $("btn-create-batch").addEventListener("click", () => openBatchModal(null, loadAndDraw));
      $("batch-filter-go").addEventListener("click", () => {
        search = $("batch-search").value.trim();
        statusFilter = $("batch-status-filter").value;
        loadAndDraw();
      });

      const tbody = $("batch-tbody");
      if (tbody) {
        for (const b of batches) {
          const tr = document.createElement("tr");
          tr.innerHTML = `
            <td><strong>${PM.escapeHtml(b.name)}</strong><div style="font-size:0.78rem;color:var(--slate-500);">${PM.escapeHtml(b.description || "")}</div></td>
            <td>${PM.escapeHtml(b.academic_year)}</td>
            <td>${PM.escapeHtml(b.graduation_year)}</td>
            <td><strong>${b.student_count}</strong></td>
            <td><span class="${PM.badgeClass(b.status)}">${PM.escapeHtml(b.status)}</span></td>
            <td style="white-space:nowrap;"></td>
          `;
          const actionsCell = tr.lastElementChild;

          const viewBtn = makeBtn("View", "btn btn-secondary btn-sm", () => viewBatchStudents(b));
          const editBtn = makeBtn("Edit", "btn btn-secondary btn-sm", () => openBatchModal(b, loadAndDraw));
          const toggleLabel = b.status === "active" ? "Archive" : "Reactivate";
          const nextStatus = b.status === "active" ? "archived" : "active";
          const archBtn = makeBtn(toggleLabel, "btn btn-warning btn-sm", async () => {
            await PM.request(`/api/admin/batches/${b.id}/status`, { method: "POST", body: { status: nextStatus } });
            PM.toast(`Batch ${nextStatus}`, "success");
            await loadGlobalFilters();
            await loadAndDraw();
          });
          const expBtn = makeBtn("Export", "btn btn-secondary btn-sm", () => {
            window.location.href = `/api/admin/batches/${b.id}/export`;
          });
          const delBtn = makeBtn("Delete", "btn btn-danger btn-sm", () => {
            PM.confirmAction("Delete Batch", `Delete batch '${b.name}'? Deletion is blocked if students or drives reference it.`, async () => {
              try {
                await PM.request(`/api/admin/batches/${b.id}`, { method: "DELETE" });
                PM.toast("Batch deleted", "success");
                await loadGlobalFilters();
                await loadAndDraw();
              } catch (err) {
                PM.toast(err.message, "error");
              }
            });
          });
          actionsCell.append(viewBtn, " ", editBtn, " ", archBtn, " ", expBtn, " ", delBtn);
          tbody.appendChild(tr);
        }
      }
    }
    await loadAndDraw();
  }

  function makeBtn(label, className, onClick) {
    const b = document.createElement("button");
    b.type = "button";
    b.className = className;
    b.textContent = label;
    b.addEventListener("click", onClick);
    return b;
  }

  async function viewBatchStudents(batch) {
    const { students } = await PM.request(`/api/admin/batches/${batch.id}/students`);
    const wrap = document.createElement("div");
    wrap.innerHTML = students.length
      ? `<p><strong>${students.length}</strong> student(s) in batch <strong>${PM.escapeHtml(batch.name)}</strong>.</p>
         <div class="table-wrap"><table>
           <thead><tr><th>ID Card</th><th>USN</th><th>Name</th><th>Branch</th><th>CGPA</th><th>Backlogs</th></tr></thead>
           <tbody>${students.map((s) => `
             <tr>
               <td>${PM.escapeHtml(s.id_card_number || s.usn)}</td>
               <td>${PM.escapeHtml(s.usn)}</td>
               <td>${PM.escapeHtml(s.full_name)}</td>
               <td>${PM.escapeHtml(s.branch)}</td>
               <td>${s.cgpa}</td>
               <td>${s.active_backlogs}</td>
             </tr>`).join("")}
           </tbody>
         </table></div>`
      : `<div class="empty-state">No students assigned to batch ${PM.escapeHtml(batch.name)} yet.</div>`;
    PM.openModal(`Batch: ${batch.name}`, wrap, [
      { label: "Export Excel", className: "btn btn-primary", onClick: () => { window.location.href = `/api/admin/batches/${batch.id}/export`; } },
      { label: "Close", className: "btn btn-secondary", onClick: PM.closeModal },
    ]);
  }

  function openBatchModal(existing, onSaved) {
    const form = document.createElement("form");
    form.innerHTML = `
      <div id="batch-form-err" class="alert alert-error hidden"></div>
      <div class="form-grid">
        <div class="form-group">
          <label>Batch Name <span class="req">*</span></label>
          <input name="name" required placeholder="e.g. 2026-2027" value="${PM.escapeHtml(existing?.name || "")}">
        </div>
        <div class="form-group">
          <label>Academic Year / Identifier <span class="req">*</span></label>
          <input name="academic_year" required placeholder="e.g. 2026-2027" value="${PM.escapeHtml(existing?.academic_year || "")}">
        </div>
        <div class="form-group">
          <label>Graduation Year <span class="req">*</span></label>
          <input name="graduation_year" type="number" required value="${PM.escapeHtml(existing?.graduation_year || "")}">
        </div>
        <div class="form-group">
          <label>Start Year <span class="req">*</span></label>
          <input name="start_year" type="number" required value="${PM.escapeHtml(existing?.start_year || "")}">
        </div>
        <div class="form-group">
          <label>End Year <span class="req">*</span></label>
          <input name="end_year" type="number" required value="${PM.escapeHtml(existing?.end_year || "")}">
        </div>
        <div class="form-group">
          <label>Batch Status <span class="req">*</span></label>
          <select name="status">
            <option value="active" ${(!existing || existing.status === "active") ? "selected" : ""}>Active</option>
            <option value="archived" ${existing?.status === "archived" ? "selected" : ""}>Archived</option>
          </select>
        </div>
        <div class="form-group full">
          <label>Description</label>
          <textarea name="description" rows="2">${PM.escapeHtml(existing?.description || "")}</textarea>
        </div>
      </div>
    `;
    PM.openModal(existing ? `Edit Batch: ${existing.name}` : "Create New Batch", form, [
      { label: "Cancel", className: "btn btn-secondary", onClick: PM.closeModal },
      {
        label: existing ? "Save Changes" : "Create Batch",
        className: "btn btn-primary",
        onClick: async (btn) => {
          const errBox = form.querySelector("#batch-form-err");
          errBox.classList.add("hidden");
          const fd = new FormData(form);
          const payload = Object.fromEntries(fd.entries());
          btn.disabled = true;
          try {
            if (existing) {
              await PM.request(`/api/admin/batches/${existing.id}`, { method: "PUT", body: payload });
              PM.toast("Batch updated", "success");
            } else {
              await PM.request("/api/admin/batches", { method: "POST", body: payload });
              PM.toast("Batch created", "success");
            }
            PM.closeModal();
            await loadGlobalFilters();
            await onSaved();
          } catch (err) {
            errBox.textContent = err.message;
            errBox.classList.remove("hidden");
          } finally {
            btn.disabled = false;
          }
        },
      },
    ]);
  }

  // ==================== 3. STUDENT MANAGEMENT & EXCEL IMPORT ====================
  async function renderStudents(container) {
    let search = "";
    let minCgpa = "";
    let maxBacklogs = "";

    async function loadAndDraw() {
      const url = `/api/admin/students${queryParams({ search, min_cgpa: minCgpa, max_active_backlogs: maxBacklogs })}`;
      const { students } = await PM.request(url);
      container.innerHTML = `
        <div class="card">
          <div class="card-header">
            <h3 class="card-title">Student Directory (${students.length})</h3>
            <div style="display:flex;gap:8px;flex-wrap:wrap;">
              <button id="btn-add-student" class="btn btn-primary">+ Add Student</button>
              <button id="btn-import-students" class="btn btn-success">Import Excel / CSV</button>
              <button id="btn-gform-script" class="btn btn-secondary">Generate Google Form</button>
              <button id="btn-export-students" class="btn btn-secondary">Export Excel</button>
            </div>
          </div>
          <div class="filter-bar">
            <input id="st-search" type="search" placeholder="Search ID card, USN, name, email, branch..." value="${PM.escapeHtml(search)}" style="min-width:220px;">
            <input id="st-min-cgpa" type="number" step="0.1" placeholder="Min CGPA" value="${PM.escapeHtml(minCgpa)}" style="width:110px;">
            <input id="st-max-ab" type="number" placeholder="Max Backlogs" value="${PM.escapeHtml(maxBacklogs)}" style="width:130px;">
            <button id="st-filter-go" class="btn btn-secondary btn-sm">Filter</button>
          </div>
          ${students.length ? `
            <div class="table-wrap"><table>
              <thead><tr><th>ID Card / USN</th><th>Full Name</th><th>Batch</th><th>Branch</th><th>CGPA</th><th>Active Backlogs</th><th>Status</th><th>Actions</th></tr></thead>
              <tbody id="student-tbody"></tbody>
            </table></div>
          ` : `<div class="empty-state">No students match the selected filters. Add students manually or import from Excel/CSV.</div>`}
        </div>
      `;

      $("btn-add-student").addEventListener("click", () => openStudentModal(null, loadAndDraw));
      $("btn-import-students").addEventListener("click", () => openExcelImportWizard(loadAndDraw));
      $("btn-gform-script").addEventListener("click", openGoogleFormModal);
      $("btn-export-students").addEventListener("click", () => {
        window.location.href = `/api/admin/students/export${queryParams({ search, min_cgpa: minCgpa, max_active_backlogs: maxBacklogs })}`;
      });
      $("st-filter-go").addEventListener("click", () => {
        search = $("st-search").value.trim();
        minCgpa = $("st-min-cgpa").value;
        maxBacklogs = $("st-max-ab").value;
        loadAndDraw();
      });

      const tbody = $("student-tbody");
      if (tbody) {
        for (const s of students) {
          const tr = document.createElement("tr");
          tr.innerHTML = `
            <td><strong>${PM.escapeHtml(s.id_card_number || s.usn)}</strong><div style="font-size:0.75rem;color:var(--slate-500);">USN: ${PM.escapeHtml(s.usn)}</div></td>
            <td>${PM.escapeHtml(s.full_name)}<div style="font-size:0.78rem;color:var(--slate-500);">${PM.escapeHtml(s.email)}</div></td>
            <td>${PM.escapeHtml(s.batch_name)}</td>
            <td>${PM.escapeHtml(s.branch)}</td>
            <td>${s.cgpa}</td>
            <td>${s.active_backlogs}</td>
            <td><span class="${PM.badgeClass(s.status)}">${PM.escapeHtml(s.status)}</span></td>
            <td style="white-space:nowrap;"></td>
          `;
          const td = tr.lastElementChild;
          td.append(
            makeBtn("View", "btn btn-secondary btn-sm", () => viewStudentDetail(s.id)),
            " ",
            makeBtn("Edit", "btn btn-secondary btn-sm", () => openStudentModal(s, loadAndDraw)),
            " ",
            makeBtn(s.status === "active" ? "Archive" : "Activate", "btn btn-warning btn-sm", async () => {
              const next = s.status === "active" ? "archived" : "active";
              await PM.request(`/api/admin/students/${s.id}/archive`, { method: "POST", body: { status: next } });
              PM.toast(`Student ${next}`, "success");
              await loadAndDraw();
            })
          );
          tbody.appendChild(tr);
        }
      }
    }
    await loadAndDraw();
  }

  async function openGoogleFormModal() {
    try {
      const { script } = await PM.request("/api/admin/students/gform-script");
      const wrap = document.createElement("div");
      wrap.innerHTML = `
        <p style="margin-top:0;font-size:0.88rem;color:var(--slate-600);">
          This Google Apps Script creates a Google Form with your active batches from <strong>Batch Management</strong>.
          Paste it at <a href="https://script.google.com" target="_blank" rel="noopener">script.google.com</a> and run <code>createPlaceMindStudentForm()</code>.
        </p>
        <textarea id="gform-code" rows="14" style="width:100%;font-family:monospace;font-size:0.8rem;" readonly></textarea>
      `;
      wrap.querySelector("#gform-code").value = script;
      PM.openModal("Google Form Generator (.gs)", wrap, [
        { label: "Download .gs", className: "btn btn-secondary", onClick: () => { window.location.href = "/api/admin/students/gform-script?download=1"; } },
        {
          label: "Copy Script",
          className: "btn btn-primary",
          onClick: async () => {
            await navigator.clipboard.writeText(script);
            PM.toast("Google Apps Script copied to clipboard", "success");
          },
        },
        { label: "Close", className: "btn btn-secondary", onClick: PM.closeModal },
      ]);
    } catch (err) {
      PM.toast(err.message, "error");
    }
  }

  async function viewStudentDetail(studentId) {
    const { student } = await PM.request(`/api/admin/students/${studentId}`);
    const div = document.createElement("div");
    div.innerHTML = `
      <p><strong>USN:</strong> ${PM.escapeHtml(student.usn)} &middot; <strong>Batch:</strong> ${PM.escapeHtml(student.batch_name)} &middot; <strong>Branch:</strong> ${PM.escapeHtml(student.branch)}</p>
      <p><strong>Email:</strong> ${PM.escapeHtml(student.email)} &middot; <strong>CGPA:</strong> ${student.cgpa} &middot; <strong>Backlogs:</strong> ${student.active_backlogs} active / ${student.total_backlogs} total</p>
      <p><strong>Skills:</strong> ${PM.escapeHtml((student.skills || []).join(", ") || "None listed")}</p>
      <h4>Uploaded Resumes (${student.resumes?.length || 0})</h4>
      ${(student.resumes || []).map((r) => `
        <div style="margin-bottom:6px;">
          v${r.version_number} — ${PM.escapeHtml(r.file_name)} (${r.extraction_status})
          <a href="/api/admin/resumes/${r.id}/download" class="btn btn-secondary btn-sm">Download</a>
        </div>`).join("") || "<p>No resumes uploaded.</p>"}
      <h4>Applications (${student.applications?.length || 0})</h4>
      ${(student.applications || []).map((a) => `<div>Drive ${PM.escapeHtml(a.drive_id)} — <span class="${PM.badgeClass(a.status)}">${PM.escapeHtml(a.status)}</span></div>`).join("") || "<p>No applications yet.</p>"}
    `;
    PM.openModal(`Student Profile: ${student.full_name}`, div);
  }

  function openStudentModal(existing, onSaved) {
    const batches = state.metadata.batches || [];
    if (!batches.length) {
      PM.toast("Create a batch first before adding students.", "error");
      return;
    }
    const form = document.createElement("form");
    form.innerHTML = `
      <div id="st-form-err" class="alert alert-error hidden"></div>
      <div class="form-grid">
        <div class="form-group">
          <label>Batch <span class="req">*</span></label>
          <select name="batch_id" required>
            ${batches.map((b) => `<option value="${PM.escapeHtml(b.id)}" ${existing?.batch_id === b.id ? "selected" : ""}>${PM.escapeHtml(b.name)}</option>`).join("")}
          </select>
        </div>
        <div class="form-group"><label>ID Card Number (Main Password) <span class="req">*</span></label><input name="id_card_number" required value="${PM.escapeHtml(existing?.id_card_number || existing?.usn || "")}"></div>
        <div class="form-group"><label>USN / Student ID</label><input name="usn" value="${PM.escapeHtml(existing?.usn || "")}"></div>
        <div class="form-group"><label>Full Name <span class="req">*</span></label><input name="full_name" required value="${PM.escapeHtml(existing?.full_name || "")}"></div>
        <div class="form-group"><label>Institutional Email <span class="req">*</span></label><input name="email" type="email" required value="${PM.escapeHtml(existing?.email || "")}"></div>
        <div class="form-group"><label>Date of Birth <span class="req">*</span></label><input name="dob" type="date" required value="${PM.escapeHtml(existing?.dob || "")}"></div>
        <div class="form-group">
          <label>Branch / Dept <span class="req">*</span></label>
          <select name="branch" required>
            ${getBranchOptions(existing?.branch ? [existing.branch] : []).map((br) => `<option value="${PM.escapeHtml(br)}" ${(existing?.branch || "").toUpperCase() === br ? "selected" : ""}>${PM.escapeHtml(br)}</option>`).join("")}
          </select>
        </div>
        <div class="form-group"><label>Graduation Year</label><input name="graduation_year" type="number" value="${PM.escapeHtml(existing?.graduation_year || "")}"></div>
        <div class="form-group"><label>Semester</label><input name="semester" type="number" value="${PM.escapeHtml(existing?.semester || "")}"></div>
        <div class="form-group"><label>CGPA <span class="req">*</span></label><input name="cgpa" type="number" step="0.01" min="0" max="10" required value="${PM.escapeHtml(existing?.cgpa ?? "0")}"></div>
        <div class="form-group"><label>Active Backlogs <span class="req">*</span></label><input name="active_backlogs" type="number" min="0" required value="${PM.escapeHtml(existing?.active_backlogs ?? "0")}"></div>
        <div class="form-group"><label>Total Backlogs</label><input name="total_backlogs" type="number" min="0" value="${PM.escapeHtml(existing?.total_backlogs ?? "0")}"></div>
        <div class="form-group"><label>Phone</label><input name="phone" value="${PM.escapeHtml(existing?.phone || "")}"></div>
      </div>
    `;
    PM.openModal(existing ? `Edit Student: ${existing.usn}` : "Add Student", form, [
      { label: "Cancel", className: "btn btn-secondary", onClick: PM.closeModal },
      {
        label: existing ? "Save Changes" : "Add Student",
        className: "btn btn-primary",
        onClick: async (btn) => {
          const err = form.querySelector("#st-form-err");
          err.classList.add("hidden");
          const payload = Object.fromEntries(new FormData(form).entries());
          btn.disabled = true;
          try {
            if (existing) {
              await PM.request(`/api/admin/students/${existing.id}`, { method: "PUT", body: payload });
              PM.toast("Student updated", "success");
            } else {
              await PM.request("/api/admin/students", { method: "POST", body: payload });
              PM.toast("Student added", "success");
            }
            PM.closeModal();
            await loadGlobalFilters();
            await onSaved();
          } catch (e) {
            err.textContent = e.message;
            err.classList.remove("hidden");
          } finally {
            btn.disabled = false;
          }
        },
      },
    ]);
  }

  function openExcelImportWizard(onDone) {
    const batches = state.metadata.batches || [];
    if (!batches.length) {
      PM.toast("Create a batch first before importing students.", "error");
      return;
    }
    const box = document.createElement("div");
    let parsedData = null;
    let previewData = null;

    box.innerHTML = `
      <div id="imp-err" class="alert alert-error hidden"></div>
      <div class="form-grid">
        <div class="form-group">
          <label>1. Target Batch <span class="req">*</span></label>
          <select id="imp-batch">${batches.map((b) => `<option value="${PM.escapeHtml(b.id)}">${PM.escapeHtml(b.name)}</option>`).join("")}</select>
        </div>
        <div class="form-group">
          <label>2. Upload Excel (.xlsx) or CSV <span class="req">*</span></label>
          <input id="imp-file" type="file" accept=".xlsx,.csv">
        </div>
      </div>
      <button id="imp-parse-btn" type="button" class="btn btn-primary btn-sm">Upload &amp; Inspect Columns</button>
      <div id="imp-mapping-area" class="hidden" style="margin-top:16px;"></div>
      <div id="imp-preview-area" class="hidden" style="margin-top:16px;"></div>
    `;

    PM.openModal("Student Excel / CSV Import Wizard", box, [
      { label: "Close", className: "btn btn-secondary", onClick: PM.closeModal },
    ]);

    box.querySelector("#imp-parse-btn").addEventListener("click", async () => {
      const errBox = box.querySelector("#imp-err");
      errBox.classList.add("hidden");
      const fileInput = box.querySelector("#imp-file");
      if (!fileInput.files.length) {
        errBox.textContent = "Select an .xlsx or .csv file first.";
        errBox.classList.remove("hidden");
        return;
      }
      const fd = new FormData();
      fd.append("file", fileInput.files[0]);
      try {
        parsedData = await PM.request("/api/admin/students/import/parse", { method: "POST", body: fd });
        renderMappingStep();
      } catch (err) {
        errBox.textContent = err.message;
        errBox.classList.remove("hidden");
      }
    });

    function renderMappingStep() {
      const area = box.querySelector("#imp-mapping-area");
      area.classList.remove("hidden");
      area.innerHTML = `
        <h4>3. Map Spreadsheet Columns (${parsedData.total_rows} rows found)</h4>
        <div class="form-grid">
          ${parsedData.standard_fields.map((f) => `
            <div class="form-group">
              <label>${PM.escapeHtml(f)}</label>
              <select data-map-field="${PM.escapeHtml(f)}">
                <option value="">-- Ignore --</option>
                ${parsedData.headers.map((h) => `<option value="${PM.escapeHtml(h)}" ${parsedData.suggested_mapping[f] === h ? "selected" : ""}>${PM.escapeHtml(h)}</option>`).join("")}
              </select>
            </div>`).join("")}
        </div>
        <button id="imp-validate-btn" type="button" class="btn btn-primary btn-sm">Validate &amp; Preview</button>
      `;
      area.querySelector("#imp-validate-btn").addEventListener("click", async () => {
        const mapping = {};
        area.querySelectorAll("select[data-map-field]").forEach((s) => {
          if (s.value) mapping[s.dataset.mapField] = s.value;
        });
        previewData = await PM.request("/api/admin/students/import/validate", {
          method: "POST",
          body: { batch_id: box.querySelector("#imp-batch").value, rows: parsedData.rows, mapping },
        });
        renderPreviewStep(mapping);
      });
    }

    function renderPreviewStep(mapping) {
      const pArea = box.querySelector("#imp-preview-area");
      pArea.classList.remove("hidden");
      pArea.innerHTML = `
        <div class="alert alert-info">
          Valid rows: <strong>${previewData.valid_count}</strong> &middot;
          Invalid/Duplicate rows: <strong>${previewData.invalid_count}</strong>
        </div>
        ${previewData.invalid_rows.length ? `
          <div class="table-wrap" style="max-height:180px;overflow:auto;margin-bottom:10px;">
            <table><thead><tr><th>Row</th><th>Reasons</th></tr></thead>
            <tbody>${previewData.invalid_rows.map((r) => `<tr><td>${r.row_number}</td><td>${PM.escapeHtml(r.reasons.join("; "))}</td></tr>`).join("")}</tbody></table>
          </div>
          <button id="imp-err-dl" type="button" class="btn btn-secondary btn-sm">Download Error Report (CSV)</button>
        ` : ""}
        <button id="imp-commit-btn" type="button" class="btn btn-success btn-sm" ${previewData.valid_count === 0 ? "disabled" : ""}>Confirm Import (${previewData.valid_count} Students)</button>
      `;
      pArea.querySelector("#imp-err-dl")?.addEventListener("click", async () => {
        const resp = await PM.request("/api/admin/students/import/error-report", {
          method: "POST",
          body: { failed_rows: previewData.invalid_rows },
        });
        const blob = await resp.blob();
        const url = URL.createObjectURL(blob);
        const a = document.createElement("a");
        a.href = url;
        a.download = "student_import_errors.csv";
        a.click();
      });
      pArea.querySelector("#imp-commit-btn")?.addEventListener("click", async () => {
        const res = await PM.request("/api/admin/students/import/commit", {
          method: "POST",
          body: { batch_id: box.querySelector("#imp-batch").value, rows: parsedData.rows, mapping },
        });
        PM.toast(`Imported ${res.imported_count} student(s). Failed: ${res.failed_count}.`, "success");
        PM.closeModal();
        await loadGlobalFilters();
        await onDone();
      });
    }
  }

  // ==================== 4. COMPANY MANAGEMENT ====================
  async function renderCompanies(container) {
    let search = "";
    async function loadAndDraw() {
      const { companies } = await PM.request(`/api/admin/companies?search=${encodeURIComponent(search)}`);
      container.innerHTML = `
        <div class="card">
          <div class="card-header">
            <h3 class="card-title">Companies (${companies.length})</h3>
            <button id="btn-add-company" class="btn btn-primary">+ Add Company</button>
          </div>
          <div class="filter-bar">
            <input id="comp-search" type="search" placeholder="Search company, industry, location..." value="${PM.escapeHtml(search)}" style="min-width:240px;">
            <button id="comp-filter-go" class="btn btn-secondary btn-sm">Search</button>
          </div>
          ${companies.length ? `
            <div class="table-wrap"><table>
              <thead><tr><th>Company</th><th>Industry</th><th>Location</th><th>HR Contact</th><th>JDs</th><th>Drives</th><th>Selected</th><th>Status</th><th>Actions</th></tr></thead>
              <tbody id="comp-tbody"></tbody>
            </table></div>
          ` : `<div class="empty-state">No companies added yet. Click <strong>Add Company</strong> to onboard a recruiting partner.</div>`}
        </div>
      `;
      $("btn-add-company").addEventListener("click", () => openCompanyModal(null, loadAndDraw));
      $("comp-filter-go").addEventListener("click", () => { search = $("comp-search").value.trim(); loadAndDraw(); });
      const tbody = $("comp-tbody");
      if (tbody) {
        for (const c of companies) {
          const tr = document.createElement("tr");
          tr.innerHTML = `
            <td><strong>${PM.escapeHtml(c.name)}</strong><div style="font-size:0.78rem;">${PM.escapeHtml(c.website || "")}</div></td>
            <td>${PM.escapeHtml(c.industry || "-")}</td>
            <td>${PM.escapeHtml(c.location || "-")}</td>
            <td>${PM.escapeHtml(c.hr_name || "-")}<div style="font-size:0.78rem;">${PM.escapeHtml(c.hr_email || "")}</div></td>
            <td>${c.jd_count}</td>
            <td>${c.drive_count}</td>
            <td>${c.selected_count}</td>
            <td><span class="${PM.badgeClass(c.status)}">${PM.escapeHtml(c.status)}</span></td>
            <td style="white-space:nowrap;"></td>
          `;
          tr.lastElementChild.append(
            makeBtn("View", "btn btn-secondary btn-sm", () => viewCompanyDetail(c.id)),
            " ",
            makeBtn("Edit", "btn btn-secondary btn-sm", () => openCompanyModal(c, loadAndDraw)),
            " ",
            makeBtn(c.status === "active" ? "Archive" : "Activate", "btn btn-warning btn-sm", async () => {
              await PM.request(`/api/admin/companies/${c.id}/archive`, {
                method: "POST",
                body: { status: c.status === "active" ? "archived" : "active" },
              });
              await loadGlobalFilters();
              await loadAndDraw();
            }),
            " ",
            makeBtn("Delete", "btn btn-danger btn-sm", () => {
              PM.confirmAction("Delete Company", `Delete '${c.name}'? Blocked if JDs or drives exist.`, async () => {
                try {
                  await PM.request(`/api/admin/companies/${c.id}`, { method: "DELETE" });
                  PM.toast("Company deleted", "success");
                  await loadGlobalFilters();
                  await loadAndDraw();
                } catch (e) { PM.toast(e.message, "error"); }
              });
            })
          );
          tbody.appendChild(tr);
        }
      }
    }
    await loadAndDraw();
  }

  async function viewCompanyDetail(companyId) {
    const { company } = await PM.request(`/api/admin/companies/${companyId}`);
    const div = document.createElement("div");
    div.innerHTML = `
      <p><strong>Industry:</strong> ${PM.escapeHtml(company.industry || "-")} &middot; <strong>Location:</strong> ${PM.escapeHtml(company.location || "-")}</p>
      <p>${PM.escapeHtml(company.description || "")}</p>
      <h4>Job Descriptions (${company.jds.length})</h4>
      ${company.jds.map((j) => `<div>${PM.escapeHtml(j.title)} — <span class="${PM.badgeClass(j.status)}">${PM.escapeHtml(j.status)}</span></div>`).join("") || "<p>None</p>"}
      <h4>Placement Drives (${company.drives.length})</h4>
      ${company.drives.map((d) => `<div>${PM.escapeHtml(d.drive_name)} — <span class="${PM.badgeClass(d.status)}">${PM.escapeHtml(d.status)}</span></div>`).join("") || "<p>None</p>"}
      <h4>Selected Students (${company.selected_students.length})</h4>
      ${company.selected_students.map((s) => `<div>${PM.escapeHtml(s.usn)} — ${PM.escapeHtml(s.student_name)} (${PM.escapeHtml(s.job_role)}, ${PM.escapeHtml(s.offer_status)})</div>`).join("") || "<p>None</p>"}
    `;
    PM.openModal(`Company: ${company.name}`, div);
  }

  function openCompanyModal(existing, onSaved) {
    const form = document.createElement("form");
    form.innerHTML = `
      <div id="comp-err" class="alert alert-error hidden"></div>
      <div class="form-grid">
        <div class="form-group"><label>Company Name <span class="req">*</span></label><input name="name" required value="${PM.escapeHtml(existing?.name || "")}"></div>
        <div class="form-group"><label>Website</label><input name="website" value="${PM.escapeHtml(existing?.website || "")}"></div>
        <div class="form-group"><label>Industry</label><input name="industry" value="${PM.escapeHtml(existing?.industry || "")}"></div>
        <div class="form-group"><label>Location</label><input name="location" value="${PM.escapeHtml(existing?.location || "")}"></div>
        <div class="form-group"><label>HR Name</label><input name="hr_name" value="${PM.escapeHtml(existing?.hr_name || "")}"></div>
        <div class="form-group"><label>HR Email</label><input name="hr_email" type="email" value="${PM.escapeHtml(existing?.hr_email || "")}"></div>
        <div class="form-group"><label>HR Phone</label><input name="hr_phone" value="${PM.escapeHtml(existing?.hr_phone || "")}"></div>
        <div class="form-group full"><label>Description</label><textarea name="description" rows="3">${PM.escapeHtml(existing?.description || "")}</textarea></div>
      </div>
    `;
    PM.openModal(existing ? `Edit Company: ${existing.name}` : "Add Company", form, [
      { label: "Cancel", className: "btn btn-secondary", onClick: PM.closeModal },
      {
        label: existing ? "Save Changes" : "Create Company",
        className: "btn btn-primary",
        onClick: async (btn) => {
          const errBox = form.querySelector("#comp-err");
          errBox.classList.add("hidden");
          const payload = Object.fromEntries(new FormData(form).entries());
          btn.disabled = true;
          try {
            if (existing) {
              await PM.request(`/api/admin/companies/${existing.id}`, { method: "PUT", body: payload });
              PM.toast("Company updated", "success");
            } else {
              await PM.request("/api/admin/companies", { method: "POST", body: payload });
              PM.toast("Company created", "success");
            }
            PM.closeModal();
            await loadGlobalFilters();
            await onSaved();
          } catch (e) {
            errBox.textContent = e.message;
            errBox.classList.remove("hidden");
          } finally {
            btn.disabled = false;
          }
        },
      },
    ]);
  }

  // ==================== 5. JD MANAGEMENT (COMPLETE CRUD) ====================
  async function renderJDs(container) {
    let search = "";
    let statusFilter = "";

    async function loadAndDraw() {
      const url = `/api/admin/jds${queryParams({ search, status: statusFilter })}`;
      const { jds } = await PM.request(url);

      container.innerHTML = `
        <div class="card">
          <div class="card-header">
            <h3 class="card-title">Job Descriptions (${jds.length})</h3>
            <button id="btn-add-jd" class="btn btn-primary">+ Add New JD</button>
          </div>
          <div class="filter-bar">
            <input id="jd-search" type="search" placeholder="Search job title, role, company..." value="${PM.escapeHtml(search)}" style="min-width:240px;">
            <select id="jd-status-filter">
              <option value="">All Statuses</option>
              <option value="draft" ${statusFilter === "draft" ? "selected" : ""}>Draft</option>
              <option value="published" ${statusFilter === "published" ? "selected" : ""}>Published</option>
              <option value="unpublished" ${statusFilter === "unpublished" ? "selected" : ""}>Unpublished</option>
              <option value="archived" ${statusFilter === "archived" ? "selected" : ""}>Archived</option>
            </select>
            <button id="jd-filter-go" class="btn btn-secondary btn-sm">Apply</button>
          </div>
          ${jds.length ? `
            <div class="table-wrap"><table>
              <thead><tr><th>Company</th><th>Job Title</th><th>Type</th><th>Eligible Batches</th><th>Branches</th><th>Min CGPA</th><th>Created</th><th>Status</th><th>Updated</th><th>Actions</th></tr></thead>
              <tbody id="jd-tbody"></tbody>
            </table></div>
          ` : `<div class="empty-state">No job descriptions found. Click <strong>Add New JD</strong> to create one.</div>`}
        </div>
      `;

      $("btn-add-jd").addEventListener("click", () => openJDModal(null, loadAndDraw));
      $("jd-filter-go").addEventListener("click", () => {
        search = $("jd-search").value.trim();
        statusFilter = $("jd-status-filter").value;
        loadAndDraw();
      });

      const tbody = $("jd-tbody");
      if (tbody) {
        for (const j of jds) {
          const tr = document.createElement("tr");
          tr.innerHTML = `
            <td>${PM.escapeHtml(j.company_name)}</td>
            <td><strong>${PM.escapeHtml(j.title)}</strong><div style="font-size:0.75rem;color:var(--slate-500);">v${j.current_version} &middot; ${PM.escapeHtml(j.role_name)}</div></td>
            <td>${PM.escapeHtml(j.employment_type)}</td>
            <td>${PM.escapeHtml((j.eligible_batch_names || []).join(", ") || "Drive-selected")}</td>
            <td>${PM.escapeHtml((j.eligible_branches || []).join(", ") || "All")}</td>
            <td>${j.min_cgpa}</td>
            <td>${PM.formatDate(j.created_at)}</td>
            <td><span class="${PM.badgeClass(j.status)}">${PM.escapeHtml(j.status)}</span></td>
            <td>${PM.formatDate(j.updated_at)}</td>
            <td style="white-space:nowrap;"></td>
          `;
          const td = tr.lastElementChild;
          const pubNext = j.status === "published" ? "unpublished" : "published";
          const pubLabel = j.status === "published" ? "Unpublish" : "Publish";
          td.append(
            makeBtn("View", "btn btn-secondary btn-sm", () => viewJDDetail(j.id)),
            " ",
            makeBtn("Edit", "btn btn-secondary btn-sm", async () => {
              const { jd } = await PM.request(`/api/admin/jds/${j.id}`);
              openJDModal(jd, loadAndDraw);
            }),
            " ",
            makeBtn(pubLabel, "btn btn-success btn-sm", async () => {
              await PM.request(`/api/admin/jds/${j.id}/status`, { method: "POST", body: { status: pubNext } });
              PM.toast(`JD ${pubNext}`, "success");
              await loadAndDraw();
            }),
            " ",
            makeBtn("Duplicate", "btn btn-secondary btn-sm", async () => {
              await PM.request(`/api/admin/jds/${j.id}/duplicate`, { method: "POST" });
              PM.toast("JD duplicated", "success");
              await loadAndDraw();
            }),
            " ",
            makeBtn("Sync Drive", "btn btn-primary btn-sm", async () => {
              try {
                await PM.request(`/api/admin/jds/${j.id}/sync-drive`, { method: "POST" });
                PM.toast("Placement drive synced & eligible students notified", "success");
                await loadGlobalFilters();
                await loadAndDraw();
              } catch (e) { PM.toast(e.message, "error"); }
            }),
            " ",
            makeBtn("Archive", "btn btn-warning btn-sm", async () => {
              await PM.request(`/api/admin/jds/${j.id}/status`, { method: "POST", body: { status: "archived" } });
              PM.toast("JD archived", "success");
              await loadAndDraw();
            }),
            " ",
            makeBtn("Delete", "btn btn-danger btn-sm", () => {
              PM.confirmAction("Delete Job Description", `Delete JD '${j.title}'? If referenced by drives, it will be safely archived instead.`, async () => {
                const res = await PM.request(`/api/admin/jds/${j.id}`, { method: "DELETE" });
                PM.toast(res.message, "success");
                await loadAndDraw();
              });
            })
          );
          tbody.appendChild(tr);
        }
      }
    }
    await loadAndDraw();
  }

  async function viewJDDetail(jdId) {
    const { jd } = await PM.request(`/api/admin/jds/${jdId}`);
    const div = document.createElement("div");
    div.innerHTML = `
      <p><strong>Company:</strong> ${PM.escapeHtml(jd.company_name)} &middot; <strong>Role:</strong> ${PM.escapeHtml(jd.role_name)} &middot; <strong>Version:</strong> v${jd.current_version}</p>
      <p><strong>Type:</strong> ${PM.escapeHtml(jd.employment_type)} (${PM.escapeHtml(jd.opportunity_category)}) &middot; <strong>CTC:</strong> ${PM.escapeHtml(jd.package_ctc || "-")} &middot; <strong>Min CGPA:</strong> ${jd.min_cgpa}</p>
      <p><strong>Required Skills:</strong> ${PM.escapeHtml((jd.required_skills || []).join(", ") || "-")}</p>
      <p><strong>Preferred Skills:</strong> ${PM.escapeHtml((jd.preferred_skills || []).join(", ") || "-")}</p>
      <p><strong>Submission Deadline:</strong> ${PM.escapeHtml(jd.submission_deadline || "Not set")} &middot; <strong>Target Candidates:</strong> ${PM.escapeHtml(jd.target_candidates_count ?? "-")} &middot; <strong>Min ATS Relevance:</strong> ${jd.min_ats_relevance_score ?? 50}%</p>
      <p><strong>Required Student Documents:</strong> ${PM.escapeHtml((jd.required_documents || []).map((d) => `${d.field_name} (${d.file_type}${d.use_for_ats ? ", ATS" : ""}${d.required ? ", required" : ""})`).join(", ") || "None")}</p>
      <hr>
      <h4>Job Description</h4>
      <div id="jd-desc-render"></div>
      <h4>Responsibilities</h4>
      <p style="white-space:pre-wrap;">${PM.escapeHtml(jd.responsibilities || "-")}</p>
      <h4>Version History (${jd.versions?.length || 0})</h4>
      ${(jd.versions || []).map((v) => `<div style="font-size:0.82rem;">v${v.version_number} (${PM.formatDate(v.created_at)}): ${PM.escapeHtml(v.change_summary)}</div>`).join("")}
    `;
    div.querySelector("#jd-desc-render").innerHTML = jd.description_html || `<p>${PM.escapeHtml(jd.description_text)}</p>`;
    PM.openModal(`JD: ${jd.title}`, div);
  }

  function openJDModal(existing, onSaved) {
    const companies = state.metadata.companies || [];
    const batches = state.metadata.batches || [];
    if (!companies.length) {
      PM.toast("Create a company first before creating a JD.", "error");
      return;
    }
    const existingBatchSet = new Set(existing?.eligible_batch_ids || []);
    const existingBranchSet = new Set((existing?.eligible_branches || []).map((b) => String(b).trim().toUpperCase()));
    const form = document.createElement("form");
    form.innerHTML = `
      <div id="jd-form-err" class="alert alert-error hidden"></div>
      <div class="form-grid">
        <div class="form-group">
          <label>Company <span class="req">*</span></label>
          <select name="company_id" required>
            ${companies.map((c) => `<option value="${PM.escapeHtml(c.id)}" ${existing?.company_id === c.id ? "selected" : ""}>${PM.escapeHtml(c.name)}</option>`).join("")}
          </select>
        </div>
        <div class="form-group"><label>Job Title <span class="req">*</span></label><input name="title" required value="${PM.escapeHtml(existing?.title || "")}"></div>
        <div class="form-group"><label>Job Role <span class="req">*</span></label><input name="role_name" required value="${PM.escapeHtml(existing?.role_name || "")}"></div>
        <div class="form-group">
          <label>Employment Type</label>
          <select name="employment_type">
            ${["Full-time", "Internship", "Part-time", "Contract"].map((t) => `<option ${existing?.employment_type === t ? "selected" : ""}>${t}</option>`).join("")}
          </select>
        </div>
        <div class="form-group">
          <label>Opportunity Category</label>
          <select name="opportunity_category">
            ${["Permanent job", "Internship", "Internship + full-time conversion"].map((t) => `<option ${existing?.opportunity_category === t ? "selected" : ""}>${t}</option>`).join("")}
          </select>
        </div>
        <div class="form-group"><label>Package / CTC</label><input name="package_ctc" placeholder="e.g. 12 LPA" value="${PM.escapeHtml(existing?.package_ctc || "")}"></div>
        <div class="form-group"><label>Internship Stipend</label><input name="internship_stipend" placeholder="e.g. 35,000/month" value="${PM.escapeHtml(existing?.internship_stipend || "")}"></div>
        <div class="form-group"><label>Internship Duration</label><input name="internship_duration" placeholder="e.g. 6 months" value="${PM.escapeHtml(existing?.internship_duration || "")}"></div>
        <div class="form-group"><label>Minimum CGPA</label><input name="min_cgpa" type="number" step="0.01" min="0" max="10" value="${PM.escapeHtml(existing?.min_cgpa ?? "0")}"></div>
        <div class="form-group"><label>Max Active Backlogs</label><input name="max_active_backlogs" type="number" min="0" value="${PM.escapeHtml(existing?.max_active_backlogs ?? "0")}"></div>
        <div class="form-group"><label>Max Total Backlogs</label><input name="max_total_backlogs" type="number" min="0" value="${PM.escapeHtml(existing?.max_total_backlogs ?? "")}"></div>
        <div class="form-group"><label>Graduation Year</label><input name="graduation_year" type="number" value="${PM.escapeHtml(existing?.graduation_year ?? "")}"></div>
        <div class="form-group"><label>Status</label>
          <select name="status">
            ${["draft", "published", "unpublished", "archived"].map((s) => `<option value="${s}" ${(existing?.status || "published") === s ? "selected" : ""}>${s}</option>`).join("")}
          </select>
        </div>
        <div class="form-group full">
          <label>Eligible Branches (visible ONLY to students of selected branches)</label>
          <div class="multi-select-box">
            ${getBranchOptions(existing?.eligible_branches || []).map((br) => `
              <label class="multi-select-item">
                <input type="checkbox" name="jd_branches" value="${PM.escapeHtml(br)}" ${existingBranchSet.has(br) ? "checked" : ""} style="width:auto;">
                <span>${PM.escapeHtml(br)}</span>
              </label>`).join("")}
          </div>
        </div>
        <div class="form-group"><label>Submission Deadline (Date &amp; Time)</label><input name="submission_deadline" type="datetime-local" value="${PM.escapeHtml((existing?.submission_deadline || "").slice(0, 16))}"></div>
        <div class="form-group"><label>Target Candidates to Select (Top N)</label><input name="target_candidates_count" type="number" min="1" placeholder="e.g. 10" value="${PM.escapeHtml(existing?.target_candidates_count ?? "")}"></div>
        <div class="form-group"><label>Min ATS Relevance Score (%)</label><input name="min_ats_relevance_score" type="number" min="0" max="100" step="1" value="${PM.escapeHtml(existing?.min_ats_relevance_score ?? "50")}"></div>
        <div class="form-group full">
          <label style="display:flex;align-items:center;gap:8px;">
            <input type="checkbox" name="sync_drive" ${!existing || existing.drive_count > 0 ? "checked" : ""} style="width:auto;">
            <span>Synchronize with Placement Drive &amp; notify eligible students</span>
          </label>
        </div>
        <div class="form-group full">
          <div style="display:flex;justify-content:space-between;align-items:center;margin-bottom:6px;">
            <label style="margin:0;">Required Student Documents (Dynamic Fields)</label>
            <button type="button" id="jd-add-doc-btn" class="btn btn-secondary btn-sm">+ Add Document Field</button>
          </div>
          <div id="jd-docs-list" style="display:flex;flex-direction:column;gap:8px;"></div>
        </div>
        <div class="form-group full"><label>Required Skills (comma-separated)</label><input name="required_skills" placeholder="Python, SQL, Flask, LangChain" value="${PM.escapeHtml((existing?.required_skills || []).join(", "))}"></div>
        <div class="form-group full"><label>Preferred Skills (comma-separated)</label><input name="preferred_skills" placeholder="Docker, AWS" value="${PM.escapeHtml((existing?.preferred_skills || []).join(", "))}"></div>
        <div class="form-group full">
          <label>Eligible Batches (optional JD-level default)</label>
          <div class="multi-select-box">
            ${batches.map((b) => `
              <label class="multi-select-item">
                <input type="checkbox" name="jd_batch_ids" value="${PM.escapeHtml(b.id)}" ${existingBatchSet.has(b.id) ? "checked" : ""} style="width:auto;">
                <span>${PM.escapeHtml(b.name)} (${PM.escapeHtml(b.status)})</span>
              </label>`).join("") || "<span style='color:var(--slate-500);'>No batches created yet.</span>"}
          </div>
        </div>
        <div class="form-group full">
          <label>JD Description (Rich Text Editor) <span class="req">*</span></label>
          <div class="rte-toolbar">
            <button type="button" class="btn btn-secondary btn-sm" data-cmd="bold">Bold</button>
            <button type="button" class="btn btn-secondary btn-sm" data-cmd="italic">Italic</button>
            <button type="button" class="btn btn-secondary btn-sm" data-cmd="insertUnorderedList">Bullet List</button>
            <button type="button" class="btn btn-secondary btn-sm" data-cmd="insertOrderedList">Numbered List</button>
          </div>
          <div id="jd-rte" class="rte-editor" contenteditable="true"></div>
        </div>
        <div class="form-group full"><label>Responsibilities</label><textarea name="responsibilities" rows="3">${PM.escapeHtml(existing?.responsibilities || "")}</textarea></div>
        <div class="form-group full"><label>Educational Qualifications</label><input name="educational_qualifications" value="${PM.escapeHtml(existing?.educational_qualifications || "")}"></div>
        <div class="form-group full"><label>Additional Requirements</label><textarea name="additional_requirements" rows="2">${PM.escapeHtml(existing?.additional_requirements || "")}</textarea></div>
        ${existing ? `<div class="form-group full"><label>Change Summary</label><input name="change_summary" value="Updated job description"></div>` : ""}
      </div>
    `;

    const rte = form.querySelector("#jd-rte");
    rte.innerHTML = existing?.description_html || (existing?.description_text ? `<p>${PM.escapeHtml(existing.description_text)}</p>` : "");
    form.querySelectorAll(".rte-toolbar button").forEach((b) => {
      b.addEventListener("click", () => {
        document.execCommand(b.dataset.cmd, false, null);
        rte.focus();
      });
    });

    const docsList = form.querySelector("#jd-docs-list");
    function addDocRow(doc = { field_name: "", file_type: "pdf", required: true, use_for_ats: true }) {
      const useAtsChecked = doc.use_for_ats !== undefined ? Boolean(doc.use_for_ats) : (doc.file_type !== "image");
      const row = document.createElement("div");
      row.className = "jd-doc-row";
      row.style.cssText = "display:flex;gap:8px;align-items:center;flex-wrap:wrap;";
      row.innerHTML = `
        <input type="text" class="jd-doc-name" placeholder="Field name (e.g. Resume, Photo)" value="${PM.escapeHtml(doc.field_name || "")}" style="flex:2;min-width:150px;">
        <select class="jd-doc-type" style="flex:1;min-width:120px;">
          <option value="pdf" ${doc.file_type === "pdf" ? "selected" : ""}>PDF (.pdf)</option>
          <option value="word" ${doc.file_type === "word" ? "selected" : ""}>Word (.doc/.docx)</option>
          <option value="csv" ${doc.file_type === "csv" ? "selected" : ""}>CSV (.csv)</option>
          <option value="image" ${doc.file_type === "image" ? "selected" : ""}>Image / Photo</option>
        </select>
        <label style="display:flex;align-items:center;gap:4px;font-weight:400;"><input type="checkbox" class="jd-doc-req" ${doc.required !== false ? "checked" : ""} style="width:auto;"> Required</label>
        <label style="display:flex;align-items:center;gap:4px;font-weight:400;" title="Include this document in automatic ATS scoring"><input type="checkbox" class="jd-doc-ats" ${useAtsChecked ? "checked" : ""} style="width:auto;"> Use for ATS</label>
        <button type="button" class="btn btn-danger btn-sm jd-doc-del">Remove</button>
      `;
      const typeSel = row.querySelector(".jd-doc-type");
      const atsCb = row.querySelector(".jd-doc-ats");
      typeSel.addEventListener("change", () => {
        if (typeSel.value === "image") atsCb.checked = false;
      });
      row.querySelector(".jd-doc-del").addEventListener("click", () => row.remove());
      docsList.appendChild(row);
    }
    (existing?.required_documents || []).forEach(addDocRow);
    form.querySelector("#jd-add-doc-btn").addEventListener("click", () => addDocRow());

    PM.openModal(existing ? `Edit JD: ${existing.title}` : "Add New Job Description", form, [
      { label: "Cancel", className: "btn btn-secondary", onClick: PM.closeModal },
      {
        label: existing ? "Save & Update JD" : "Create JD",
        className: "btn btn-primary",
        onClick: async (btn) => {
          const errBox = form.querySelector("#jd-form-err");
          errBox.classList.add("hidden");
          const fd = new FormData(form);
          const payload = Object.fromEntries(fd.entries());
          delete payload.jd_batch_ids;
          delete payload.jd_branches;
          payload.eligible_batch_ids = Array.from(form.querySelectorAll('input[name="jd_batch_ids"]:checked')).map((c) => c.value);
          payload.eligible_branches = Array.from(form.querySelectorAll('input[name="jd_branches"]:checked')).map((c) => c.value);
          payload.sync_drive = Boolean(form.querySelector('input[name="sync_drive"]')?.checked);
          payload.required_documents = Array.from(docsList.querySelectorAll(".jd-doc-row"))
            .map((r) => ({
              field_name: r.querySelector(".jd-doc-name").value.trim(),
              file_type: r.querySelector(".jd-doc-type").value,
              required: r.querySelector(".jd-doc-req").checked,
              use_for_ats: r.querySelector(".jd-doc-ats").checked,
            }))
            .filter((d) => d.field_name);
          payload.description_html = rte.innerHTML;
          payload.description_text = rte.innerText.trim();

          btn.disabled = true;
          try {
            if (existing) {
              await PM.request(`/api/admin/jds/${existing.id}`, { method: "PUT", body: payload });
              PM.toast("JD updated in place (new version recorded)", "success");
            } else {
              await PM.request("/api/admin/jds", { method: "POST", body: payload });
              PM.toast("JD created", "success");
            }
            PM.closeModal();
            await onSaved();
          } catch (e) {
            errBox.textContent = e.message;
            errBox.classList.remove("hidden");
          } finally {
            btn.disabled = false;
          }
        },
      },
    ]);
  }

  // ==================== 6. PLACEMENT DRIVES ====================
  async function renderDrives(container) {
    let search = "";
    async function loadAndDraw() {
      const { drives } = await PM.request(`/api/admin/drives${queryParams({ search })}`);
      container.innerHTML = `
        <div class="card">
          <div class="card-header">
            <h3 class="card-title">Placement Drives (${drives.length})</h3>
            <button id="btn-create-drive" class="btn btn-primary">+ Create Placement Drive</button>
          </div>
          <div class="filter-bar">
            <input id="drv-search" type="search" placeholder="Search drive, company, JD..." value="${PM.escapeHtml(search)}" style="min-width:240px;">
            <button id="drv-search-go" class="btn btn-secondary btn-sm">Search</button>
          </div>
          ${drives.filter((d) => d.deadline_selection_report?.has_irrelevant_selections).map((d) => `
            <div class="alert alert-warning">
              <strong>Relevance Alert (${PM.escapeHtml(d.drive_name)}):</strong> ${PM.escapeHtml(d.deadline_selection_report.warning_message)}
            </div>
          `).join("")}
          ${drives.length ? `
            <div class="table-wrap"><table>
              <thead><tr><th>Drive</th><th>Company / JD</th><th>Targeted Batches</th><th>Deadline / Target</th><th>Min CGPA</th><th>Applicants</th><th>Status</th><th>Actions</th></tr></thead>
              <tbody id="drv-tbody"></tbody>
            </table></div>
          ` : `<div class="empty-state">No placement drives yet. Create a drive linked to an existing JD and select eligible batches.</div>`}
        </div>
      `;
      $("btn-create-drive").addEventListener("click", () => openDriveModal(null, loadAndDraw));
      $("drv-search-go").addEventListener("click", () => { search = $("drv-search").value.trim(); loadAndDraw(); });

      const tbody = $("drv-tbody");
      if (tbody) {
        for (const d of drives) {
          const tr = document.createElement("tr");
          tr.innerHTML = `
            <td><strong>${PM.escapeHtml(d.drive_name)}</strong><div style="font-size:0.75rem;color:var(--slate-500);">${PM.escapeHtml(d.drive_date || "Date TBA")}</div></td>
            <td>${PM.escapeHtml(d.company_name)}<div style="font-size:0.75rem;color:var(--slate-500);">${PM.escapeHtml(d.jd_title)}</div></td>
            <td>${PM.escapeHtml((d.batch_names || []).join(", "))}</td>
            <td>${PM.escapeHtml((d.application_deadline || "-").slice(0, 16))}<div style="font-size:0.75rem;color:var(--slate-500);">Target: ${PM.escapeHtml(d.openings_count ?? "-")}</div></td>
            <td>${d.min_cgpa}</td>
            <td>${d.applicant_count}</td>
            <td><span class="${PM.badgeClass(d.status)}">${PM.escapeHtml(d.status)}</span></td>
            <td style="white-space:nowrap;"></td>
          `;
          const td = tr.lastElementChild;
          const nextPub = d.status === "published" ? "unpublished" : "published";
          td.append(
            makeBtn("Edit", "btn btn-secondary btn-sm", async () => {
              const { drive } = await PM.request(`/api/admin/drives/${d.id}`);
              openDriveModal(drive, loadAndDraw);
            }),
            " ",
            makeBtn(d.status === "published" ? "Unpublish" : "Publish", "btn btn-success btn-sm", async () => {
              await PM.request(`/api/admin/drives/${d.id}/status`, { method: "POST", body: { status: nextPub } });
              PM.toast(`Drive ${nextPub}`, "success");
              await loadGlobalFilters();
              await loadAndDraw();
            }),
            " ",
            makeBtn("Run Deadline Selection", "btn btn-primary btn-sm", async () => {
              try {
                const { report } = await PM.request(`/api/admin/drives/${d.id}/process-deadline`, { method: "POST", body: { force: true } });
                PM.toast(report.warning_message || "Deadline selection processed", report.has_irrelevant_selections ? "info" : "success");
                await loadAndDraw();
              } catch (e) { PM.toast(e.message, "error"); }
            }),
            " ",
            makeBtn(d.status === "applications_closed" ? "Reopen" : "Close Apps", "btn btn-warning btn-sm", async () => {
              const next = d.status === "applications_closed" ? "published" : "applications_closed";
              await PM.request(`/api/admin/drives/${d.id}/status`, { method: "POST", body: { status: next } });
              await loadAndDraw();
            }),
            " ",
            makeBtn("Duplicate", "btn btn-secondary btn-sm", async () => {
              await PM.request(`/api/admin/drives/${d.id}/duplicate`, { method: "POST" });
              PM.toast("Drive duplicated", "success");
              await loadAndDraw();
            })
          );
          tbody.appendChild(tr);
        }
      }
    }
    await loadAndDraw();
  }

  async function openDriveModal(existing, onSaved) {
    const [{ jds }, { batches }] = await Promise.all([
      PM.request("/api/admin/jds"),
      PM.request("/api/admin/batches"),
    ]);
    if (!jds.length) {
      PM.toast("Create a Job Description first.", "error");
      return;
    }
    if (!batches.length) {
      PM.toast("Create at least one Batch first.", "error");
      return;
    }

    const selectedBatches = new Set(existing?.batch_ids || []);
    const selectedBranches = new Set((existing?.branches || []).map((b) => String(b).trim().toUpperCase()));
    const w = existing?.ats_weights || {
      technical_skills: 30, project_relevance: 25, internship_relevance: 15,
      jd_contextual_match: 15, certifications: 5, relevant_experience: 10,
    };

    const form = document.createElement("form");
    form.innerHTML = `
      <div id="drv-err" class="alert alert-error hidden"></div>
      <div class="form-grid">
        <div class="form-group full">
          <label>Job Description <span class="req">*</span></label>
          <select name="jd_id" id="drv-jd-select" ${existing ? "disabled" : ""}>
            ${jds.map((j) => `<option value="${PM.escapeHtml(j.id)}" ${existing?.jd_id === j.id ? "selected" : ""}>${PM.escapeHtml(j.company_name)} — ${PM.escapeHtml(j.title)} (${PM.escapeHtml(j.status)})</option>`).join("")}
          </select>
        </div>
        <div class="form-group"><label>Drive Name / Reference <span class="req">*</span></label><input name="drive_name" required value="${PM.escapeHtml(existing?.drive_name || "")}"></div>
        <div class="form-group"><label>Reference Code</label><input name="reference_code" value="${PM.escapeHtml(existing?.reference_code || "")}"></div>
        <div class="form-group"><label>Min CGPA (Drive Override)</label><input name="min_cgpa" type="number" step="0.01" value="${PM.escapeHtml(existing?.min_cgpa ?? "0")}"></div>
        <div class="form-group"><label>Max Active Backlogs</label><input name="max_active_backlogs" type="number" min="0" value="${PM.escapeHtml(existing?.max_active_backlogs ?? "0")}"></div>
        <div class="form-group"><label>Max Total Backlogs</label><input name="max_total_backlogs" type="number" min="0" value="${PM.escapeHtml(existing?.max_total_backlogs ?? "")}"></div>
        <div class="form-group"><label>Openings</label><input name="openings_count" type="number" min="1" value="${PM.escapeHtml(existing?.openings_count ?? "")}"></div>
        <div class="form-group"><label>Status</label>
          <select name="status">
            ${["draft", "published", "unpublished", "applications_closed", "completed", "cancelled", "archived"].map((s) => `<option value="${s}" ${(existing?.status || "draft") === s ? "selected" : ""}>${s}</option>`).join("")}
          </select>
        </div>
        <div class="form-group"><label>Application Deadline</label><input name="application_deadline" type="datetime-local" value="${PM.escapeHtml((existing?.application_deadline || "").slice(0, 16))}"></div>
        <div class="form-group"><label>Drive Date</label><input name="drive_date" type="date" value="${PM.escapeHtml(existing?.drive_date || "")}"></div>
        <div class="form-group"><label>Reporting Time</label><input name="reporting_time" placeholder="09:30 AM" value="${PM.escapeHtml(existing?.reporting_time || "")}"></div>
        <div class="form-group"><label>Venue / Meeting Link</label><input name="venue_or_link" value="${PM.escapeHtml(existing?.venue_or_link || "")}"></div>
        <div class="form-group full" style="font-size:0.82rem;color:var(--slate-600);margin-top:-6px;">
          When selections are finalized, adding or updating <strong>Drive Date</strong> / <strong>Reporting Time</strong> notifies <strong>only selected candidates</strong>.
        </div>
        <div class="form-group full">
          <label>Eligible Branches</label>
          <div class="multi-select-box">
            ${getBranchOptions(existing?.branches || []).map((br) => `
              <label class="multi-select-item">
                <input type="checkbox" name="drv_branches" value="${PM.escapeHtml(br)}" ${selectedBranches.has(br) ? "checked" : ""} style="width:auto;">
                <span>${PM.escapeHtml(br)}</span>
              </label>`).join("")}
          </div>
        </div>
        <div class="form-group full">
          <label>Eligible Batches (Mandatory — searchable dynamic selector) <span class="req">*</span></label>
          <input id="drv-batch-search" type="search" placeholder="Filter batches..." style="margin-bottom:6px;">
          <div id="drv-batch-list" class="multi-select-box">
            ${batches.map((b) => `
              <label class="multi-select-item" data-bname="${PM.escapeHtml(b.name.toLowerCase())}">
                <input type="checkbox" name="batch_ids" value="${PM.escapeHtml(b.id)}" ${selectedBatches.has(b.id) ? "checked" : ""} style="width:auto;">
                <span>${PM.escapeHtml(b.name)} (Grad ${b.graduation_year}, ${b.student_count} students, ${PM.escapeHtml(b.status)})</span>
              </label>`).join("")}
          </div>
        </div>
        <div class="form-group full">
          <label>ATS Scoring Weights (must total 100%)</label>
          <div class="form-grid">
            <div class="form-group"><label>Technical Skills %</label><input name="w_technical_skills" type="number" value="${w.technical_skills}"></div>
            <div class="form-group"><label>Projects %</label><input name="w_project_relevance" type="number" value="${w.project_relevance}"></div>
            <div class="form-group"><label>Internships %</label><input name="w_internship_relevance" type="number" value="${w.internship_relevance}"></div>
            <div class="form-group"><label>JD Context %</label><input name="w_jd_contextual_match" type="number" value="${w.jd_contextual_match}"></div>
            <div class="form-group"><label>Certifications %</label><input name="w_certifications" type="number" value="${w.certifications}"></div>
            <div class="form-group"><label>Experience %</label><input name="w_relevant_experience" type="number" value="${w.relevant_experience}"></div>
          </div>
        </div>
        <div class="form-group full"><label>Instructions</label><textarea name="instructions" rows="2">${PM.escapeHtml(existing?.instructions || "")}</textarea></div>
      </div>
    `;

    form.querySelector("#drv-batch-search").addEventListener("input", (e) => {
      const q = e.target.value.trim().toLowerCase();
      form.querySelectorAll("#drv-batch-list .multi-select-item").forEach((el) => {
        el.style.display = el.dataset.bname.includes(q) ? "flex" : "none";
      });
    });

    PM.openModal(existing ? `Edit Drive: ${existing.drive_name}` : "Create Placement Drive", form, [
      { label: "Cancel", className: "btn btn-secondary", onClick: PM.closeModal },
      {
        label: existing ? "Save Drive" : "Create Drive",
        className: "btn btn-primary",
        onClick: async (btn) => {
          const errBox = form.querySelector("#drv-err");
          errBox.classList.add("hidden");
          const fd = new FormData(form);
          const payload = Object.fromEntries(fd.entries());
          delete payload.drv_branches;
          payload.batch_ids = Array.from(form.querySelectorAll('input[name="batch_ids"]:checked')).map((c) => c.value);
          payload.branches = Array.from(form.querySelectorAll('input[name="drv_branches"]:checked')).map((c) => c.value);
          payload.ats_weights = {
            technical_skills: Number(payload.w_technical_skills),
            project_relevance: Number(payload.w_project_relevance),
            internship_relevance: Number(payload.w_internship_relevance),
            jd_contextual_match: Number(payload.w_jd_contextual_match),
            certifications: Number(payload.w_certifications),
            relevant_experience: Number(payload.w_relevant_experience),
          };
          btn.disabled = true;
          try {
            if (existing) {
              await PM.request(`/api/admin/drives/${existing.id}`, { method: "PUT", body: payload });
              PM.toast("Placement drive updated", "success");
            } else {
              await PM.request("/api/admin/drives", { method: "POST", body: payload });
              PM.toast("Placement drive created", "success");
            }
            PM.closeModal();
            await loadGlobalFilters();
            await onSaved();
          } catch (e) {
            errBox.textContent = e.message;
            errBox.classList.remove("hidden");
          } finally {
            btn.disabled = false;
          }
        },
      },
    ]);
  }

  // ==================== 7. APPLICATIONS ====================
  async function renderApplications(container) {
    const drives = state.metadata.drives || [];
    let driveFilter = "";
    let statusFilter = "";
    let search = "";

    async function loadAndDraw() {
      const { applications } = await PM.request(
        `/api/admin/applications${queryParams({ drive_id: driveFilter, status: statusFilter, search })}`
      );
      container.innerHTML = `
        <div class="card">
          <div class="card-header"><h3 class="card-title">Student Applications (${applications.length})</h3></div>
          <div class="filter-bar">
            <select id="app-drv-filter">
              <option value="">All Drives</option>
              ${drives.map((d) => `<option value="${PM.escapeHtml(d.id)}" ${driveFilter === d.id ? "selected" : ""}>${PM.escapeHtml(d.company_name)} — ${PM.escapeHtml(d.drive_name)}</option>`).join("")}
            </select>
            <select id="app-st-filter">
              <option value="">All Statuses</option>
              ${["applied", "under_screening", "ai_shortlist_recommended", "admin_shortlisted", "not_shortlisted", "selected", "offer_received", "offer_accepted", "joined"].map((s) => `<option value="${s}" ${statusFilter === s ? "selected" : ""}>${s}</option>`).join("")}
            </select>
            <input id="app-search" type="search" placeholder="Search USN, student..." value="${PM.escapeHtml(search)}">
            <button id="app-go" class="btn btn-secondary btn-sm">Apply</button>
          </div>
          ${applications.length ? `
            <div class="table-wrap"><table>
              <thead><tr><th>USN</th><th>Student</th><th>Batch / Branch</th><th>CGPA</th><th>Drive</th><th>ATS Score</th><th>Quality Score</th><th>Status</th><th>Action</th></tr></thead>
              <tbody id="app-tbody"></tbody>
            </table></div>
          ` : `<div class="empty-state">No student applications found for current filters.</div>`}
        </div>
      `;
      $("app-go").addEventListener("click", () => {
        driveFilter = $("app-drv-filter").value;
        statusFilter = $("app-st-filter").value;
        search = $("app-search").value.trim();
        loadAndDraw();
      });
      const tbody = $("app-tbody");
      if (tbody) {
        for (const a of applications) {
          const tr = document.createElement("tr");
          tr.innerHTML = `
            <td>${PM.escapeHtml(a.student_usn)}</td>
            <td>${PM.escapeHtml(a.student_name)}</td>
            <td>${PM.escapeHtml(a.batch_name)} / ${PM.escapeHtml(a.branch)}</td>
            <td>${a.cgpa}</td>
            <td>${PM.escapeHtml(a.company_name)} — ${PM.escapeHtml(a.drive_name)}</td>
            <td>${a.ats_score != null ? `<strong>${a.ats_score}%</strong> ${a.score_verified ? '<span class="badge badge-green">Verified</span>' : ""}` : "-"}</td>
            <td>${a.resume_quality_score != null ? `${a.resume_quality_score}/100` : "-"}</td>
            <td><span class="${PM.badgeClass(a.status)}">${PM.escapeHtml(a.status)}</span></td>
            <td></td>
          `;
          tr.lastElementChild.append(
            makeBtn("Run AI ATS", "btn btn-primary btn-sm", async (btn) => {
              btn.disabled = true;
              try {
                await PM.request(`/api/admin/applications/${a.id}/ai-screen`, { method: "POST" });
                PM.toast("ATS screening completed", "success");
                await loadAndDraw();
              } catch (e) { PM.toast(e.message, "error"); }
              finally { btn.disabled = false; }
            })
          );
          tbody.appendChild(tr);
        }
      }
    }
    await loadAndDraw();
  }

  // ==================== 8. AI RESUME SCREENING ====================
  async function renderAIScreening(container) {
    const drives = state.metadata.drives || [];
    const [{ executions }, { jobs }, vStats] = await Promise.all([
      PM.request("/api/admin/ai/executions"),
      PM.request("/api/admin/jobs"),
      PM.request("/api/admin/ai/vector-stats"),
    ]);
    container.innerHTML = `
      <div class="card">
        <div class="card-header"><h3 class="card-title">Bulk LangGraph ATS Screening</h3></div>
        <div class="filter-bar">
          <select id="ai-drv-select">
            <option value="">Select Placement Drive...</option>
            ${drives.map((d) => `<option value="${PM.escapeHtml(d.id)}">${PM.escapeHtml(d.company_name)} — ${PM.escapeHtml(d.drive_name)} (${d.applicant_count} applicants)</option>`).join("")}
          </select>
          <button id="ai-run-bulk" class="btn btn-primary">Run Bulk LangGraph ATS Screening</button>
        </div>
        <p style="font-size:0.85rem;color:var(--slate-600);margin:0;">
          Unchanged resumes are automatically skipped via SHA-256 caching. One failed or scanned resume will not halt screening for other applicants.
        </p>
      </div>
      <div class="card">
        <div class="card-header">
          <h3 class="card-title">LangChain + FAISS Semantic Resume Search</h3>
          <span class="badge badge-blue">Indexed Resumes: ${vStats.resumes?.indexed_documents || 0} (${vStats.resumes?.total_vectors || 0} chunks)</span>
        </div>
        <div class="filter-bar">
          <input id="faiss-query" type="search" placeholder="Search skills/projects semantically (e.g. Python Flask LangGraph RAG)..." style="flex:1;min-width:260px;">
          <button id="faiss-search-btn" class="btn btn-primary btn-sm">Semantic Search</button>
        </div>
        <div id="faiss-results"></div>
      </div>
      <div class="grid-2">
        <div class="card">
          <div class="card-header"><h3 class="card-title">Background Screening Jobs</h3></div>
          <div class="table-wrap"><table>
            <thead><tr><th>Type</th><th>Status</th><th>Attempts</th><th>Result / Error</th></tr></thead>
            <tbody>${jobs.map((j) => `<tr><td>${PM.escapeHtml(j.job_type)}</td><td><span class="${PM.badgeClass(j.status)}">${PM.escapeHtml(j.status)}</span></td><td>${j.attempts}</td><td>${PM.escapeHtml(j.error_message || JSON.stringify(j.result))}</td></tr>`).join("") || '<tr><td colspan="4">No jobs yet.</td></tr>'}</tbody>
          </table></div>
        </div>
        <div class="card">
          <div class="card-header"><h3 class="card-title">LangGraph Execution Audit</h3></div>
          <div class="table-wrap"><table>
            <thead><tr><th>Workflow</th><th>Status</th><th>Model</th><th>Started</th></tr></thead>
            <tbody>${executions.slice(0, 15).map((ex) => `<tr><td>${PM.escapeHtml(ex.workflow_name)}</td><td><span class="${PM.badgeClass(ex.status)}">${PM.escapeHtml(ex.status)}</span></td><td>${PM.escapeHtml(ex.model_name)}</td><td>${PM.formatDate(ex.started_at)}</td></tr>`).join("") || '<tr><td colspan="4">No executions yet.</td></tr>'}</tbody>
          </table></div>
        </div>
      </div>
    `;
    $("ai-run-bulk").addEventListener("click", async (e) => {
      const btn = e.currentTarget;
      const did = $("ai-drv-select").value;
      if (!did) { PM.toast("Select a placement drive first.", "error"); return; }
      btn.disabled = true;
      try {
        const res = await PM.request(`/api/admin/drives/${did}/ai-screen`, { method: "POST", body: { sync: false } });
        const job = res.job || {};
        if (job.status === "completed") {
          PM.toast(`Verified precomputed ATS scores for ${job.result?.succeeded ?? 0} applicant(s)`, "success");
        } else {
          PM.toast("Bulk LangGraph ATS screening queued for remaining unscored applicants", "success");
        }
        await renderAIScreening(container);
      } catch (err) {
        PM.toast(err.message || "Failed to queue bulk ATS screening", "error");
      } finally {
        btn.disabled = false;
      }
    });
    if (state.section === "ai_screening" && jobs.some((j) => j.status === "queued" || j.status === "running")) {
      setTimeout(() => {
        if (state.section === "ai_screening") renderAIScreening(container);
      }, 3000);
    }
    $("faiss-search-btn").addEventListener("click", async (e) => {
      const btn = e.currentTarget;
      const q = $("faiss-query").value.trim();
      if (!q) { PM.toast("Enter a semantic query.", "error"); return; }
      btn.disabled = true;
      try {
        const { results } = await PM.request("/api/admin/ai/semantic-search", {
          method: "POST",
          body: {
            query: q,
            batch_id: state.filters.batch_id || null,
            branch: state.filters.branch || null,
            top_k: 10,
          },
        });
        $("faiss-results").innerHTML = results.length
          ? `<div class="table-wrap"><table><thead><tr><th>Student</th><th>USN / Branch</th><th>Similarity</th><th>Matched Chunk Snippet</th></tr></thead><tbody>
              ${results.map((r) => `<tr><td>${PM.escapeHtml(r.metadata?.full_name || r.entity_id)}</td><td>${PM.escapeHtml(r.metadata?.usn || "-")} / ${PM.escapeHtml(r.metadata?.branch || "-")}</td><td><strong>${r.score}%</strong></td><td><small>${PM.escapeHtml(r.matched_chunks?.[0]?.snippet || "")}</small></td></tr>`).join("")}
            </tbody></table></div>`
          : `<div class="empty-state">No matching resume embeddings found.</div>`;
      } catch (err) {
        PM.toast(err.message || "Semantic search failed", "error");
      } finally {
        btn.disabled = false;
      }
    });
  }

  // ==================== 9. SHORTLISTING ====================
  async function renderShortlisting(container) {
    const drives = state.metadata.drives || [];
    let selectedDrive = drives[0]?.id || "";

    async function loadWorkspace() {
      if (!selectedDrive) {
        container.innerHTML = `<div class="empty-state">Create a placement drive first to manage shortlisting.</div>`;
        return;
      }
      const ws = await PM.request(`/api/admin/drives/${selectedDrive}/shortlist`);
      const sum = ws.summary;
      const cands = ws.candidates;
      const dReport = ws.drive?.deadline_selection_report;

      container.innerHTML = `
        <div class="card">
          <div class="card-header"><h3 class="card-title">Human-in-the-Loop Shortlisting</h3></div>
          ${dReport && dReport.processed_at ? `
            <div class="alert ${dReport.has_irrelevant_selections ? "alert-warning" : "alert-info"}">
              <strong>Deadline Auto-Selection Report:</strong> ${PM.escapeHtml(dReport.warning_message || "")}
              ${(dReport.irrelevant_selected_candidates || []).length ? `<div style="margin-top:6px;font-size:0.82rem;">Low-relevance selected: ${dReport.irrelevant_selected_candidates.map((c) => `${PM.escapeHtml(c.usn)} (${PM.escapeHtml(c.full_name)}, ${c.ats_score}%)`).join(", ")}</div>` : ""}
            </div>
          ` : ""}
          <div class="filter-bar">
            <select id="sl-drive-sel">
              ${drives.map((d) => `<option value="${PM.escapeHtml(d.id)}" ${d.id === selectedDrive ? "selected" : ""}>${PM.escapeHtml(d.company_name)} — ${PM.escapeHtml(d.drive_name)}</option>`).join("")}
            </select>
            <input id="sl-top-n" type="number" min="1" value="50" style="width:90px;" title="Shortlist size">
            <button id="sl-ai-rec" class="btn btn-primary btn-sm">AI Recommend Top N</button>
            <button id="sl-publish" class="btn btn-success btn-sm">Publish Final Shortlist</button>
          </div>
          <div class="kpi-grid">
            <div class="kpi-card"><div class="kpi-label">Eligible Pool</div><div class="kpi-value">${sum.eligible_students_pool}</div></div>
            <div class="kpi-card"><div class="kpi-label">Ineligible Pool</div><div class="kpi-value">${sum.ineligible_students_pool}</div></div>
            <div class="kpi-card"><div class="kpi-label">Total Applicants</div><div class="kpi-value">${sum.total_applicants}</div></div>
            <div class="kpi-card"><div class="kpi-label">AI Recommended</div><div class="kpi-value">${sum.ai_recommended}</div></div>
            <div class="kpi-card"><div class="kpi-label">Admin Shortlisted</div><div class="kpi-value">${sum.admin_shortlisted}</div></div>
          </div>
          ${cands.length ? `
            <div class="table-wrap"><table>
              <thead><tr><th>Select</th><th>Rank</th><th>USN / Name</th><th>Batch / Branch</th><th>CGPA</th><th>ATS Score</th><th>Quality</th><th>AI Rec</th><th>Status</th><th>Override Reason</th></tr></thead>
              <tbody>
                ${cands.map((c) => `
                  <tr>
                    <td><input type="checkbox" class="sl-check" data-appid="${PM.escapeHtml(c.id)}" ${c.status === "admin_shortlisted" || c.ai_recommended ? "checked" : ""} style="width:auto;"></td>
                    <td>#${c.rank}</td>
                    <td><strong>${PM.escapeHtml(c.student_usn)}</strong><div>${PM.escapeHtml(c.student_name)}</div></td>
                    <td>${PM.escapeHtml(c.batch_name)} / ${PM.escapeHtml(c.branch)}</td>
                    <td>${c.cgpa}</td>
                    <td><strong>${c.ats_score != null ? `${c.ats_score}%` : "-"}</strong> ${c.score_verified ? '<span class="badge badge-green">Verified</span>' : ""}</td>
                    <td>${c.resume_quality_score != null ? c.resume_quality_score : "-"}</td>
                    <td>${c.ai_recommended ? '<span class="badge badge-blue">Recommended</span>' : "-"}</td>
                    <td><span class="${PM.badgeClass(c.status)}">${PM.escapeHtml(c.status)}</span></td>
                    <td><input type="text" class="sl-reason" data-appid="${PM.escapeHtml(c.id)}" placeholder="Reason if overriding AI" value="${PM.escapeHtml(c.override_reason || "")}"></td>
                  </tr>`).join("")}
              </tbody>
            </table></div>
          ` : `<div class="empty-state">No applicants for this drive yet.</div>`}
        </div>
      `;

      $("sl-drive-sel").addEventListener("change", (e) => { selectedDrive = e.target.value; loadWorkspace(); });
      $("sl-ai-rec").addEventListener("click", async () => {
        const topN = Number($("sl-top-n").value || 20);
        await PM.request(`/api/admin/drives/${selectedDrive}/shortlist/recommend`, { method: "POST", body: { top_n: topN } });
        PM.toast(`AI recommended top ${topN} candidates`, "success");
        await loadWorkspace();
      });
      $("sl-publish").addEventListener("click", async () => {
        const ids = Array.from(container.querySelectorAll(".sl-check:checked")).map((cb) => cb.dataset.appid);
        const reasons = {};
        container.querySelectorAll(".sl-reason").forEach((inp) => {
          if (inp.value.trim()) reasons[inp.dataset.appid] = inp.value.trim();
        });
        const res = await PM.request(`/api/admin/drives/${selectedDrive}/shortlist/publish`, {
          method: "POST",
          body: { shortlisted_application_ids: ids, override_reasons: reasons },
        });
        PM.toast(`Shortlist published: ${res.shortlisted_count} shortlisted.`, "success");
        await loadWorkspace();
      });
    }
    await loadWorkspace();
  }

  // ==================== 10. ROUNDS & SCHEDULING ====================
  async function renderRounds(container) {
    const drives = state.metadata.drives || [];
    let selectedDrive = drives[0]?.id || "";

    async function loadAndDraw() {
      if (!selectedDrive) {
        container.innerHTML = `<div class="empty-state">Create a placement drive first to schedule rounds.</div>`;
        return;
      }
      const { rounds } = await PM.request(`/api/admin/drives/${selectedDrive}/rounds`);
      container.innerHTML = `
        <div class="card">
          <div class="card-header">
            <h3 class="card-title">Recruitment Rounds</h3>
            <button id="btn-add-round" class="btn btn-primary">+ Add Round</button>
          </div>
          <div class="filter-bar">
            <select id="rnd-drive-sel">
              ${drives.map((d) => `<option value="${PM.escapeHtml(d.id)}" ${d.id === selectedDrive ? "selected" : ""}>${PM.escapeHtml(d.company_name)} — ${PM.escapeHtml(d.drive_name)}</option>`).join("")}
            </select>
          </div>
          ${rounds.length ? `
            <div class="table-wrap"><table>
              <thead><tr><th>Order</th><th>Title</th><th>Date &amp; Time</th><th>Venue</th><th>Status</th><th>Actions</th></tr></thead>
              <tbody id="rnd-tbody"></tbody>
            </table></div>
          ` : `<div class="empty-state">No rounds scheduled for this drive yet.</div>`}
        </div>
      `;
      $("rnd-drive-sel").addEventListener("change", (e) => { selectedDrive = e.target.value; loadAndDraw(); });
      $("btn-add-round").addEventListener("click", () => openRoundModal(selectedDrive, null, loadAndDraw));

      const tbody = $("rnd-tbody");
      if (tbody) {
        for (const r of rounds) {
          const tr = document.createElement("tr");
          tr.innerHTML = `
            <td>#${r.display_order}</td>
            <td><strong>${PM.escapeHtml(r.title)}</strong><div style="font-size:0.78rem;color:var(--slate-500);">${PM.escapeHtml(r.description || "")}</div></td>
            <td>${PM.escapeHtml(r.round_date || "TBA")} ${PM.escapeHtml(r.start_time || "")}${r.end_time ? ` - ${PM.escapeHtml(r.end_time)}` : ""}</td>
            <td>${PM.escapeHtml(r.venue || "-")}</td>
            <td><span class="${PM.badgeClass(r.status)}">${PM.escapeHtml(r.status)}</span></td>
            <td style="white-space:nowrap;"></td>
          `;
          tr.lastElementChild.append(
            makeBtn("Edit", "btn btn-secondary btn-sm", () => openRoundModal(selectedDrive, r, loadAndDraw)),
            " ",
            makeBtn(r.status === "published" ? "Complete" : "Publish", "btn btn-success btn-sm", async () => {
              await PM.request(`/api/admin/rounds/${r.id}`, {
                method: "PUT",
                body: { status: r.status === "published" ? "completed" : "published" },
              });
              await loadAndDraw();
            }),
            " ",
            makeBtn("Delete", "btn btn-danger btn-sm", () => {
              PM.confirmAction("Delete Round", `Delete round '${r.title}'?`, async () => {
                await PM.request(`/api/admin/rounds/${r.id}`, { method: "DELETE" });
                await loadAndDraw();
              });
            })
          );
          tbody.appendChild(tr);
        }
      }
    }
    await loadAndDraw();
  }

  function openRoundModal(driveId, existing, onSaved) {
    const form = document.createElement("form");
    form.innerHTML = `
      <div class="form-grid">
        <div class="form-group"><label>Round Title <span class="req">*</span></label><input name="title" required placeholder="e.g. Technical Interview" value="${PM.escapeHtml(existing?.title || "")}"></div>
        <div class="form-group"><label>Order</label><input name="display_order" type="number" min="1" value="${PM.escapeHtml(existing?.display_order || "1")}"></div>
        <div class="form-group"><label>Date</label><input name="round_date" type="date" value="${PM.escapeHtml(existing?.round_date || "")}"></div>
        <div class="form-group"><label>Start Time</label><input name="start_time" placeholder="10:00 AM" value="${PM.escapeHtml(existing?.start_time || "")}"></div>
        <div class="form-group"><label>End Time</label><input name="end_time" placeholder="12:00 PM" value="${PM.escapeHtml(existing?.end_time || "")}"></div>
        <div class="form-group"><label>Venue / Link</label><input name="venue" value="${PM.escapeHtml(existing?.venue || "")}"></div>
        <div class="form-group"><label>Assessment Link</label><input name="assessment_link" value="${PM.escapeHtml(existing?.assessment_link || "")}"></div>
        <div class="form-group"><label>Status</label>
          <select name="status">
            ${["draft", "published", "completed", "cancelled"].map((s) => `<option value="${s}" ${(existing?.status || "published") === s ? "selected" : ""}>${s}</option>`).join("")}
          </select>
        </div>
        <div class="form-group full"><label>Description</label><textarea name="description" rows="2">${PM.escapeHtml(existing?.description || "")}</textarea></div>
        <div class="form-group full"><label>Instructions</label><textarea name="instructions" rows="2">${PM.escapeHtml(existing?.instructions || "")}</textarea></div>
      </div>
    `;
    PM.openModal(existing ? `Edit Round: ${existing.title}` : "Create Recruitment Round", form, [
      { label: "Cancel", className: "btn btn-secondary", onClick: PM.closeModal },
      {
        label: "Save Round",
        className: "btn btn-primary",
        onClick: async () => {
          const payload = Object.fromEntries(new FormData(form).entries());
          if (existing) {
            await PM.request(`/api/admin/rounds/${existing.id}`, { method: "PUT", body: payload });
          } else {
            await PM.request(`/api/admin/drives/${driveId}/rounds`, { method: "POST", body: payload });
          }
          PM.toast("Round saved", "success");
          PM.closeModal();
          await onSaved();
        },
      },
    ]);
  }

  // ==================== 11. DOCUMENTS & RESOURCES ====================
  async function renderDocuments(container) {
    const drives = state.metadata.drives || [];
    let selectedDrive = drives[0]?.id || "";
    async function loadAndDraw() {
      if (!selectedDrive) {
        container.innerHTML = `<div class="empty-state">Create a placement drive first to upload drive documents.</div>`;
        return;
      }
      const { documents } = await PM.request(`/api/admin/drives/${selectedDrive}/documents`);
      container.innerHTML = `
        <div class="card">
          <div class="card-header"><h3 class="card-title">Private Drive Documents</h3></div>
          <div class="filter-bar">
            <select id="doc-drive-sel">
              ${drives.map((d) => `<option value="${PM.escapeHtml(d.id)}" ${d.id === selectedDrive ? "selected" : ""}>${PM.escapeHtml(d.company_name)} — ${PM.escapeHtml(d.drive_name)}</option>`).join("")}
            </select>
          </div>
          <form id="doc-upload-form" class="form-grid" style="margin-bottom:16px;">
            <div class="form-group"><label>Document Title <span class="req">*</span></label><input id="doc-title" required placeholder="e.g. Company Presentation / Test Guidelines"></div>
            <div class="form-group"><label>Category</label>
              <select id="doc-cat">
                <option value="jd">Job Description</option>
                <option value="presentation">Company Presentation</option>
                <option value="assessment">Assessment Instructions</option>
                <option value="interview">Interview Guidelines</option>
                <option value="offer">Offer Related</option>
              </select>
            </div>
            <div class="form-group"><label>File (PDF/DOCX/PPTX/TXT) <span class="req">*</span></label><input id="doc-file" type="file" required></div>
            <div class="form-group" style="justify-content:flex-end;"><button type="submit" class="btn btn-primary">Upload Secure Document</button></div>
          </form>
          ${documents.length ? `
            <div class="table-wrap"><table>
              <thead><tr><th>Title</th><th>Category</th><th>File Name</th><th>Uploaded</th><th>Download</th></tr></thead>
              <tbody>${documents.map((doc) => `
                <tr>
                  <td>${PM.escapeHtml(doc.title)}</td>
                  <td>${PM.escapeHtml(doc.category)}</td>
                  <td>${PM.escapeHtml(doc.file_name)}</td>
                  <td>${PM.formatDate(doc.created_at)}</td>
                  <td><a class="btn btn-secondary btn-sm" href="/api/admin/documents/${doc.id}/download">Download</a></td>
                </tr>`).join("")}
              </tbody>
            </table></div>
          ` : `<div class="empty-state">No documents uploaded for this drive yet.</div>`}
        </div>
      `;
      $("doc-drive-sel").addEventListener("change", (e) => { selectedDrive = e.target.value; loadAndDraw(); });
      $("doc-upload-form").addEventListener("submit", async (e) => {
        e.preventDefault();
        const fd = new FormData();
        fd.append("title", $("doc-title").value.trim());
        fd.append("category", $("doc-cat").value);
        fd.append("file", $("doc-file").files[0]);
        await PM.request(`/api/admin/drives/${selectedDrive}/documents`, { method: "POST", body: fd });
        PM.toast("Document uploaded", "success");
        await loadAndDraw();
      });
    }
    await loadAndDraw();
  }

  // ==================== 12. STUDENT SELECTION & OFFERS ====================
  async function renderOffers(container) {
    async function loadAndDraw() {
      const { placements } = await PM.request(`/api/admin/placements${queryParams()}`);
      container.innerHTML = `
        <div class="card">
          <div class="card-header">
            <h3 class="card-title">Selections &amp; Offers (${placements.length})</h3>
            <button id="btn-record-offer" class="btn btn-primary">+ Record Selection / Offer</button>
          </div>
          ${placements.length ? `
            <div class="table-wrap"><table>
              <thead><tr><th>USN / Student</th><th>Batch / Branch</th><th>Company / Role</th><th>Type</th><th>CTC / Stipend</th><th>Offer Status</th><th>Actions</th></tr></thead>
              <tbody id="offer-tbody"></tbody>
            </table></div>
          ` : `<div class="empty-state">No official selections or offers recorded yet.</div>`}
        </div>
      `;
      $("btn-record-offer").addEventListener("click", () => openOfferModal(null, loadAndDraw));
      const tbody = $("offer-tbody");
      if (tbody) {
        for (const p of placements) {
          const tr = document.createElement("tr");
          tr.innerHTML = `
            <td><strong>${PM.escapeHtml(p.usn)}</strong><div>${PM.escapeHtml(p.student_name)}</div></td>
            <td>${PM.escapeHtml(p.batch_name)} / ${PM.escapeHtml(p.branch)}</td>
            <td><strong>${PM.escapeHtml(p.company_name)}</strong><div>${PM.escapeHtml(p.job_role)}</div></td>
            <td>${PM.escapeHtml(p.employment_type)}<div style="font-size:0.75rem;">${PM.escapeHtml(p.opportunity_category)}</div></td>
            <td>${p.ctc_lpa ? `${p.ctc_lpa} LPA` : "-"}${p.stipend_monthly ? ` / ₹${p.stipend_monthly}/mo` : ""}</td>
            <td><span class="${PM.badgeClass(p.offer_status)}">${PM.escapeHtml(p.offer_status)}</span></td>
            <td></td>
          `;
          tr.lastElementChild.append(
            makeBtn("Update Status", "btn btn-secondary btn-sm", () => openOfferModal(p, loadAndDraw))
          );
          tbody.appendChild(tr);
        }
      }
    }
    await loadAndDraw();
  }

  async function openOfferModal(existing, onSaved) {
    const [{ students }, { companies }, { drives }] = await Promise.all([
      PM.request("/api/admin/students"),
      PM.request("/api/admin/companies"),
      PM.request("/api/admin/drives"),
    ]);
    const form = document.createElement("form");
    form.innerHTML = `
      <div class="form-grid">
        <div class="form-group">
          <label>Student <span class="req">*</span></label>
          <select name="student_id" ${existing ? "disabled" : ""}>
            ${students.map((s) => `<option value="${PM.escapeHtml(s.id)}" ${existing?.student_id === s.id ? "selected" : ""}>${PM.escapeHtml(s.usn)} — ${PM.escapeHtml(s.full_name)}</option>`).join("")}
          </select>
        </div>
        <div class="form-group">
          <label>Company <span class="req">*</span></label>
          <select name="company_id" ${existing ? "disabled" : ""}>
            ${companies.map((c) => `<option value="${PM.escapeHtml(c.id)}" ${existing?.company_id === c.id ? "selected" : ""}>${PM.escapeHtml(c.name)}</option>`).join("")}
          </select>
        </div>
        <div class="form-group">
          <label>Placement Drive (optional)</label>
          <select name="drive_id" ${existing ? "disabled" : ""}>
            <option value="">-- Direct / Off-drive --</option>
            ${drives.map((d) => `<option value="${PM.escapeHtml(d.id)}" ${existing?.drive_id === d.id ? "selected" : ""}>${PM.escapeHtml(d.company_name)} — ${PM.escapeHtml(d.drive_name)}</option>`).join("")}
          </select>
        </div>
        <div class="form-group"><label>Job Role <span class="req">*</span></label><input name="job_role" required value="${PM.escapeHtml(existing?.job_role || "")}"></div>
        <div class="form-group"><label>Employment Type</label>
          <select name="employment_type">
            ${["Full-time", "Part-time", "Internship", "Contract"].map((t) => `<option ${existing?.employment_type === t ? "selected" : ""}>${t}</option>`).join("")}
          </select>
        </div>
        <div class="form-group"><label>Opportunity Category</label>
          <select name="opportunity_category">
            ${["Permanent job", "Internship", "Internship + full-time conversion"].map((t) => `<option ${existing?.opportunity_category === t ? "selected" : ""}>${t}</option>`).join("")}
          </select>
        </div>
        <div class="form-group"><label>CTC (LPA)</label><input name="ctc_lpa" type="number" step="0.01" value="${PM.escapeHtml(existing?.ctc_lpa ?? "")}"></div>
        <div class="form-group"><label>Monthly Stipend</label><input name="stipend_monthly" type="number" step="100" value="${PM.escapeHtml(existing?.stipend_monthly ?? "")}"></div>
        <div class="form-group"><label>Internship Duration</label><input name="internship_duration" value="${PM.escapeHtml(existing?.internship_duration || "")}"></div>
        <div class="form-group"><label>Offer Status</label>
          <select name="offer_status">
            ${["selected", "offer_received", "offer_accepted", "offer_declined", "joined", "withdrawn"].map((s) => `<option value="${s}" ${(existing?.offer_status || "selected") === s ? "selected" : ""}>${s}</option>`).join("")}
          </select>
        </div>
        <div class="form-group"><label>Selection Date</label><input name="selection_date" type="date" value="${PM.escapeHtml(existing?.selection_date || "")}"></div>
        <div class="form-group"><label>Joining Date</label><input name="joining_date" type="date" value="${PM.escapeHtml(existing?.joining_date || "")}"></div>
        <div class="form-group full"><label>Remarks</label><textarea name="remarks" rows="2">${PM.escapeHtml(existing?.remarks || "")}</textarea></div>
      </div>
    `;
    PM.openModal(existing ? "Update Selection / Offer" : "Record Student Selection / Offer", form, [
      { label: "Cancel", className: "btn btn-secondary", onClick: PM.closeModal },
      {
        label: "Save Offer",
        className: "btn btn-primary",
        onClick: async () => {
          const payload = Object.fromEntries(new FormData(form).entries());
          if (existing) {
            await PM.request(`/api/admin/placements/${existing.id}`, { method: "PUT", body: payload });
          } else {
            await PM.request("/api/admin/placements", { method: "POST", body: payload });
          }
          PM.toast("Selection/offer saved", "success");
          PM.closeModal();
          await onSaved();
        },
      },
    ]);
  }

  // ==================== 13. ANALYTICS ====================
  async function renderAnalytics(container) {
    const data = await PM.request(`/api/admin/analytics${queryParams()}`);
    const s = data.summary;
    container.innerHTML = `
      <div class="card">
        <div class="card-header">
          <h3 class="card-title">Placement Analytics &amp; Reports</h3>
          <div style="display:flex;gap:8px;">
            <a class="btn btn-secondary btn-sm" href="/api/admin/analytics/export/excel${queryParams()}">Export Excel</a>
            <a class="btn btn-primary btn-sm" href="/api/admin/analytics/export/pdf${queryParams()}">Export PDF</a>
          </div>
        </div>
        <div class="kpi-grid">
          <div class="kpi-card"><div class="kpi-label">Registered</div><div class="kpi-value">${s.registered_students}</div></div>
          <div class="kpi-card"><div class="kpi-label">Distinct Placed</div><div class="kpi-value">${s.selected_students}</div></div>
          <div class="kpi-card"><div class="kpi-label">Placement %</div><div class="kpi-value">${s.placement_percentage}%</div></div>
          <div class="kpi-card"><div class="kpi-label">Total Offers</div><div class="kpi-value">${s.total_offers_issued}</div></div>
          <div class="kpi-card"><div class="kpi-label">Multiple Offers</div><div class="kpi-value">${s.multiple_offer_students}</div></div>
          <div class="kpi-card"><div class="kpi-label">Highest CTC</div><div class="kpi-value">${s.highest_ctc_lpa} LPA</div></div>
          <div class="kpi-card"><div class="kpi-label">Average CTC</div><div class="kpi-value">${s.average_ctc_lpa} LPA</div></div>
          <div class="kpi-card"><div class="kpi-label">Median CTC</div><div class="kpi-value">${s.median_ctc_lpa} LPA</div></div>
          <div class="kpi-card"><div class="kpi-label">Full-Time Offers</div><div class="kpi-value">${s.fulltime_offers}</div></div>
          <div class="kpi-card"><div class="kpi-label">Internships</div><div class="kpi-value">${s.internship_offers}</div></div>
          <div class="kpi-card"><div class="kpi-label">Joined</div><div class="kpi-value">${s.students_joined}</div></div>
        </div>
      </div>

      <div class="grid-2">
        <div class="card"><h3 class="card-title">Branch-Wise Placement %</h3><canvas id="an-branch-chart" height="200"></canvas></div>
        <div class="card"><h3 class="card-title">Company-Wise Offers</h3><canvas id="an-comp-chart" height="200"></canvas></div>
      </div>

      <div class="card">
        <h3 class="card-title" style="margin-bottom:12px;">Batch-Wise Breakdown</h3>
        <div class="table-wrap"><table>
          <thead><tr><th>Batch</th><th>Status</th><th>Students</th><th>Placed</th><th>Placement %</th><th>Avg CTC</th><th>Highest CTC</th></tr></thead>
          <tbody>${data.batch_wise.map((b) => `
            <tr><td>${PM.escapeHtml(b.batch_name)}</td><td>${PM.escapeHtml(b.status)}</td><td>${b.total_students}</td><td>${b.placed_students}</td><td>${b.placement_percentage}%</td><td>${b.average_ctc} LPA</td><td>${b.highest_ctc} LPA</td></tr>`).join("")}
          </tbody>
        </table></div>
      </div>
    `;

    if (window.Chart) {
      if (data.branch_wise.length) {
        state.charts.branch = new Chart($("an-branch-chart"), {
          type: "bar",
          data: {
            labels: data.branch_wise.map((b) => b.branch),
            datasets: [{ label: "Placement %", data: data.branch_wise.map((b) => b.placement_percentage), backgroundColor: "#16a34a" }],
          },
          options: { responsive: true, scales: { y: { beginAtZero: true, max: 100 } } },
        });
      }
      if (data.company_wise.length) {
        state.charts.comp = new Chart($("an-comp-chart"), {
          type: "bar",
          data: {
            labels: data.company_wise.map((c) => c.company_name),
            datasets: [{ label: "Offers Issued", data: data.company_wise.map((c) => c.total_offers), backgroundColor: "#2563eb" }],
          },
          options: { responsive: true, scales: { y: { beginAtZero: true } } },
        });
      }
    }
  }

  // ==================== 14. NOTIFICATIONS ====================
  async function renderNotifications(container) {
    const { announcements } = await PM.request("/api/admin/announcements");
    const batches = state.metadata.batches || [];
    container.innerHTML = `
      <div class="card">
        <div class="card-header"><h3 class="card-title">Broadcast Placement Announcement</h3></div>
        <form id="ann-form" class="form-grid">
          <div class="form-group"><label>Title <span class="req">*</span></label><input id="ann-title" required></div>
          <div class="form-group"><label>Target Scope</label>
            <select id="ann-scope">
              <option value="all">All Active Students</option>
              <option value="batches">Selected Batches</option>
            </select>
          </div>
          <div id="ann-batch-wrap" class="form-group full hidden">
            <label>Select Target Batches</label>
            <div class="multi-select-box">
              ${batches.map((b) => `<label class="multi-select-item"><input type="checkbox" class="ann-batch-cb" value="${PM.escapeHtml(b.id)}" style="width:auto;"><span>${PM.escapeHtml(b.name)}</span></label>`).join("")}
            </div>
          </div>
          <div class="form-group full"><label>Message <span class="req">*</span></label><textarea id="ann-body" rows="3" required></textarea></div>
          <div class="form-group full"><button type="submit" class="btn btn-primary">Send Notification</button></div>
        </form>
      </div>
      <div class="card">
        <h3 class="card-title" style="margin-bottom:12px;">Sent Announcements (${announcements.length})</h3>
        ${announcements.map((a) => `<div style="padding:10px 0;border-bottom:1px solid var(--slate-200);"><strong>${PM.escapeHtml(a.title)}</strong> <span class="badge badge-slate">${PM.escapeHtml(a.target_scope)}</span><div>${PM.escapeHtml(a.body)}</div></div>`).join("") || '<div class="empty-state">No announcements sent yet.</div>'}
      </div>
    `;
    $("ann-scope").addEventListener("change", (e) => {
      $("ann-batch-wrap").classList.toggle("hidden", e.target.value !== "batches");
    });
    $("ann-form").addEventListener("submit", async (e) => {
      e.preventDefault();
      const scope = $("ann-scope").value;
      const targetIds = scope === "batches"
        ? Array.from(container.querySelectorAll(".ann-batch-cb:checked")).map((c) => c.value)
        : [];
      const res = await PM.request("/api/admin/announcements", {
        method: "POST",
        body: { title: $("ann-title").value.trim(), body: $("ann-body").value.trim(), target_scope: scope, target_ids: targetIds },
      });
      PM.toast(`Notification delivered to ${res.announcement.delivered_count} student(s).`, "success");
      await renderNotifications(container);
    });
  }

  // ==================== 15. AUDIT LOGS ====================
  async function renderAuditLogs(container) {
    const { audit_logs } = await PM.request("/api/admin/audit-logs");
    container.innerHTML = `
      <div class="card">
        <div class="card-header"><h3 class="card-title">Security &amp; Placement Audit Trail</h3></div>
        <div class="table-wrap"><table>
          <thead><tr><th>Timestamp</th><th>Actor</th><th>Action</th><th>Entity</th><th>Details</th></tr></thead>
          <tbody>
            ${audit_logs.map((l) => `
              <tr>
                <td>${PM.escapeHtml(l.created_at)}</td>
                <td>${PM.escapeHtml(l.actor_type)}: ${PM.escapeHtml(l.actor_email)}</td>
                <td><code>${PM.escapeHtml(l.action)}</code></td>
                <td>${PM.escapeHtml(l.entity_type)} (${PM.escapeHtml(l.entity_id)})</td>
                <td><small>${PM.escapeHtml(JSON.stringify(l.details))}</small></td>
              </tr>`).join("") || '<tr><td colspan="5">No audit logs recorded yet.</td></tr>'}
          </tbody>
        </table></div>
      </div>
    `;
  }

  // ==================== 16. SETTINGS ====================
  async function renderSettings(container) {
    const data = await PM.request("/api/admin/settings");
    const c = data.college || {};
    container.innerHTML = `
      <div class="card">
        <div class="card-header"><h3 class="card-title">Institution &amp; Platform Settings</h3></div>
        <p><strong>Institution Name:</strong> ${PM.escapeHtml(c.name || "")} (${PM.escapeHtml(c.code || "")})</p>
        <p><strong>Database Backend:</strong> <span class="badge badge-blue">${PM.escapeHtml(data.db_backend)}</span></p>
        <p><strong>Gemini AI Configured:</strong> <span class="badge ${data.gemini_configured ? "badge-green" : "badge-amber"}">${data.gemini_configured ? `Yes (${PM.escapeHtml(data.gemini_model)})` : "API Key Not Set"}</span></p>
        <form id="settings-form" style="max-width:480px;margin-top:16px;">
          <div class="form-group">
            <label>Placement Cell Office Contact</label>
            <input id="set-office" value="${PM.escapeHtml(c.settings?.placement_office || "")}">
          </div>
          <div class="form-group">
            <label>Data Retention Policy Note</label>
            <textarea id="set-retention" rows="3">${PM.escapeHtml(c.settings?.retention_policy || "Placement records retained per institutional academic guidelines.")}</textarea>
          </div>
          <button type="submit" class="btn btn-primary">Save Institution Settings</button>
        </form>
      </div>
    `;
    $("settings-form").addEventListener("submit", async (e) => {
      e.preventDefault();
      await PM.request("/api/admin/settings", {
        method: "PUT",
        body: {
          settings: {
            placement_office: $("set-office").value.trim(),
            retention_policy: $("set-retention").value.trim(),
          },
        },
      });
      PM.toast("Settings updated", "success");
    });
  }

  document.addEventListener("DOMContentLoaded", init);
})();
