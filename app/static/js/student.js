/** PlaceMind Student Portal SPA */
(() => {
  const PM = window.PlaceMind;
  const state = { user: null, college: null, section: "overview", dash: null };

  const SECTION_TITLES = {
    overview: "Student Overview",
    profile: "Profile & Academic Details",
    resumes: "Resumes & AI Quality Analysis",
    drives: "Eligible Placement Drives",
    applications: "My Applications & AI Feedback",
    recommendations: "AI Career Recommendations",
    offers: "Official Offers & Notifications",
  };

  const $ = (id) => document.getElementById(id);

  async function init() {
    $("student-login-form").addEventListener("submit", handleLogin);
    $("student-logout-btn").addEventListener("click", handleLogout);
    $("student-menu-toggle").addEventListener("click", () => {
      $("student-sidebar").classList.toggle("open");
    });
    $("student-refresh-btn").addEventListener("click", async (e) => {
      const btn = e.currentTarget;
      if (btn.disabled) return;
      btn.disabled = true;
      try {
        await renderSection(true);
        PM.toast("Refreshed", "success");
      } finally {
        btn.disabled = false;
      }
    });

    document.querySelectorAll("#student-nav .nav-item").forEach((btn) => {
      btn.addEventListener("click", () => {
        document.querySelectorAll("#student-nav .nav-item").forEach((b) => b.classList.remove("active"));
        btn.classList.add("active");
        state.section = btn.dataset.section;
        $("student-sidebar").classList.remove("open");
        renderSection();
      });
    });

    const me = await PM.request("/api/auth/me");
    if (me.authenticated && me.user?.role === "student") {
      enterPortal(me.user, me.college);
    }
  }

  async function handleLogin(e) {
    e.preventDefault();
    const errEl = $("student-auth-error");
    errEl.classList.add("hidden");
    try {
      const res = await PM.request("/api/auth/student/login", {
        method: "POST",
        body: {
          email: $("st-login-email").value.trim(),
          dob: $("st-login-dob").value,
          id_card_number: $("st-login-password").value.trim(),
        },
      });
      enterPortal(res.user, res.college);
    } catch (err) {
      errEl.textContent = err.message;
      errEl.classList.remove("hidden");
    }
  }

  async function handleLogout() {
    await PM.request("/api/auth/logout", { method: "POST" });
    state.user = null;
    state.dash = null;
    $("student-app-view").classList.add("hidden");
    $("student-auth-view").classList.remove("hidden");
  }

  async function enterPortal(user, college) {
    state.user = user;
    state.college = college;
    $("student-auth-view").classList.add("hidden");
    $("student-app-view").classList.remove("hidden");
    $("student-user-label").textContent = `${user.full_name} (${user.id_card_number || user.usn})`;
    if (college) $("student-college-name").textContent = college.name;
    await renderSection(true);
  }

  async function renderSection(forceReload = false) {
    $("student-section-title").textContent = SECTION_TITLES[state.section] || "Student";
    const container = $("student-content");
    if (!state.dash || forceReload) {
      container.innerHTML = `<div class="card">Loading...</div>`;
    }
    try {
      if (!state.dash || forceReload) {
        state.dash = await PM.request("/api/student/dashboard");
      }
      const map = {
        overview: renderOverview,
        profile: renderProfile,
        resumes: renderResumes,
        drives: renderDrives,
        applications: renderApplications,
        recommendations: renderRecommendations,
        offers: renderOffers,
      };
      await (map[state.section] || renderOverview)(container);
    } catch (err) {
      container.innerHTML = `<div class="alert alert-error">${PM.escapeHtml(err.message)}</div>`;
    }
  }

  function renderOverview(container) {
    const d = state.dash;
    const s = d.student;
    const qa = d.latest_quality_analysis;
    container.innerHTML = `
      <div class="kpi-grid">
        <div class="kpi-card"><div class="kpi-label">Batch / Branch</div><div class="kpi-value" style="font-size:1.15rem;">${PM.escapeHtml(s.batch_name)} / ${PM.escapeHtml(s.branch)}</div></div>
        <div class="kpi-card"><div class="kpi-label">Verified CGPA</div><div class="kpi-value">${s.cgpa}</div></div>
        <div class="kpi-card"><div class="kpi-label">Resume Quality</div><div class="kpi-value">${qa ? `${qa.quality_score}/100` : "Not Analyzed"}</div></div>
        <div class="kpi-card"><div class="kpi-label">Eligible Drives</div><div class="kpi-value">${d.eligible_drives.length}</div></div>
        <div class="kpi-card"><div class="kpi-label">Applications</div><div class="kpi-value">${s.applications.length}</div></div>
        <div class="kpi-card"><div class="kpi-label">Official Offers</div><div class="kpi-value">${d.offers.length}</div></div>
      </div>

      <div class="grid-2">
        <div class="card">
          <h3 class="card-title" style="margin-bottom:10px;">Recent Notifications</h3>
          ${d.notifications.slice(0, 6).map((n) => `
            <div style="padding:8px 0;border-bottom:1px solid var(--slate-200);">
              <strong>${PM.escapeHtml(n.title)}</strong>
              <div style="font-size:0.85rem;color:var(--slate-600);">${PM.escapeHtml(n.message)}</div>
            </div>`).join("") || '<div class="empty-state">No notifications yet.</div>'}
        </div>
        <div class="card">
          <h3 class="card-title" style="margin-bottom:10px;">Official Placement &amp; Offers</h3>
          ${d.offers.map((o) => `
            <div style="padding:8px 0;border-bottom:1px solid var(--slate-200);">
              <strong>${PM.escapeHtml(o.company_name)} — ${PM.escapeHtml(o.job_role)}</strong>
              <div><span class="${PM.badgeClass(o.offer_status)}">${PM.escapeHtml(o.offer_status)}</span> ${o.ctc_lpa ? `&middot; ${o.ctc_lpa} LPA` : ""}</div>
            </div>`).join("") || '<div class="empty-state">No official offers recorded yet.</div>'}
        </div>
      </div>
    `;
  }

  function renderProfile(container) {
    const s = state.dash.student;
    container.innerHTML = `
      <div class="card">
        <h3 class="card-title" style="margin-bottom:12px;">Verified Academic Details (Placement-Cell Controlled)</h3>
        <div class="form-grid">
          <div><strong>ID Card Number:</strong> ${PM.escapeHtml(s.id_card_number || s.usn)}</div>
          <div><strong>USN:</strong> ${PM.escapeHtml(s.usn)}</div>
          <div><strong>Full Name:</strong> ${PM.escapeHtml(s.full_name)}</div>
          <div><strong>Email:</strong> ${PM.escapeHtml(s.email)}</div>
          <div><strong>Batch:</strong> ${PM.escapeHtml(s.batch_name)}</div>
          <div><strong>Branch:</strong> ${PM.escapeHtml(s.branch)}</div>
          <div><strong>CGPA:</strong> ${s.cgpa}</div>
          <div><strong>Active Backlogs:</strong> ${s.active_backlogs}</div>
          <div><strong>Total Backlogs:</strong> ${s.total_backlogs}</div>
        </div>
      </div>
      <div class="card">
        <h3 class="card-title" style="margin-bottom:12px;">Editable Profile, Skills &amp; Projects</h3>
        <form id="st-prof-form" class="form-grid">
          <div class="form-group"><label>Phone</label><input name="phone" value="${PM.escapeHtml(s.phone || "")}"></div>
          <div class="form-group"><label>LinkedIn URL</label><input name="linkedin_url" value="${PM.escapeHtml(s.linkedin_url || "")}"></div>
          <div class="form-group"><label>GitHub URL</label><input name="github_url" value="${PM.escapeHtml(s.github_url || "")}"></div>
          <div class="form-group"><label>Portfolio URL</label><input name="portfolio_url" value="${PM.escapeHtml(s.portfolio_url || "")}"></div>
          <div class="form-group full"><label>Skills (comma-separated)</label><input name="skills" value="${PM.escapeHtml((s.skills || []).join(", "))}"></div>
          <div class="form-group full"><label>Certifications (comma-separated)</label><input name="certifications" value="${PM.escapeHtml((s.certifications || []).join(", "))}"></div>
          <div class="form-group full"><label>Bio / Career Summary</label><textarea name="bio" rows="3">${PM.escapeHtml(s.bio || "")}</textarea></div>
          <div class="form-group full"><button type="submit" class="btn btn-primary">Save Profile</button></div>
        </form>
      </div>
    `;
    $("st-prof-form").addEventListener("submit", async (e) => {
      e.preventDefault();
      const payload = Object.fromEntries(new FormData(e.target).entries());
      await PM.request("/api/student/profile", { method: "PUT", body: payload });
      PM.toast("Profile updated", "success");
      await renderSection(true);
    });
  }

  function renderResumes(container) {
    const resumes = state.dash.resumes || [];
    container.innerHTML = `
      <div class="card">
        <div class="card-header"><h3 class="card-title">Upload Resume (PDF or DOCX)</h3></div>
        <form id="st-res-form" style="display:flex;gap:10px;flex-wrap:wrap;align-items:center;">
          <input id="st-res-file" type="file" accept=".pdf,.docx" required>
          <button type="submit" class="btn btn-primary">Upload New Version</button>
        </form>
      </div>
      <div class="card">
        <h3 class="card-title" style="margin-bottom:12px;">Resume Versions &amp; AI Quality Reports</h3>
        ${resumes.map((r) => `
          <div style="border:1px solid var(--slate-200);border-radius:8px;padding:14px;margin-bottom:12px;">
            <div style="display:flex;justify-content:space-between;align-items:center;flex-wrap:wrap;gap:8px;">
              <div>
                <strong>v${r.version_number} — ${PM.escapeHtml(r.file_name)}</strong>
                ${r.is_primary ? '<span class="badge badge-green">Primary</span>' : ""}
                <span class="badge badge-slate">${PM.escapeHtml(r.extraction_status)}</span>
              </div>
              <div style="display:flex;gap:6px;">
                <a class="btn btn-secondary btn-sm" href="/api/student/resumes/${r.id}/download">Download</a>
                <button type="button" class="btn btn-primary btn-sm st-analyze-btn" data-rid="${PM.escapeHtml(r.id)}">Run AI Quality Analysis</button>
              </div>
            </div>
            ${r.quality_analysis ? `
              <div style="margin-top:12px;padding-top:12px;border-top:1px solid var(--slate-200);">
                <p><strong>Quality Score:</strong> ${r.quality_analysis.quality_score}/100 &middot; <strong>Parsing Assessment:</strong> ${PM.escapeHtml(r.quality_analysis.parsing_assessment)}</p>
                <p><strong>Issues Found:</strong> ${PM.escapeHtml((r.quality_analysis.issues_found || []).join("; ") || "None")}</p>
                <p><strong>Actionable Feedback:</strong> ${PM.escapeHtml((r.quality_analysis.actionable_feedback || []).join("; ") || "-")}</p>
              </div>` : ""}
          </div>`).join("") || '<div class="empty-state">Upload your PDF or DOCX resume to unlock AI quality scoring and ATS screening.</div>'}
      </div>
    `;
    $("st-res-form").addEventListener("submit", async (e) => {
      e.preventDefault();
      const fd = new FormData();
      fd.append("file", $("st-res-file").files[0]);
      await PM.request("/api/student/resumes", { method: "POST", body: fd });
      PM.toast("Resume uploaded & extracted", "success");
      await renderSection(true);
    });
    container.querySelectorAll(".st-analyze-btn").forEach((b) => {
      b.addEventListener("click", async () => {
        b.disabled = true;
        try {
          await PM.request(`/api/student/resumes/${b.dataset.rid}/analyze`, { method: "POST" });
          PM.toast("AI resume quality analysis complete", "success");
          await renderSection(true);
        } catch (err) { PM.toast(err.message, "error"); }
        finally { b.disabled = false; }
      });
    });
  }

  function renderDrives(container) {
    const drives = state.dash.eligible_drives || [];
    container.innerHTML = `
      <div class="card">
        <h3 class="card-title" style="margin-bottom:12px;">Eligible Placement Drives (${drives.length})</h3>
        ${drives.length ? `
          <div class="table-wrap"><table>
            <thead><tr><th>Company</th><th>Drive / Role</th><th>CTC / Stipend</th><th>Deadline</th><th>Status</th><th>Action</th></tr></thead>
            <tbody id="st-drv-tbody"></tbody>
          </table></div>
        ` : `<div class="empty-state">No active placement drives currently match your eligibility criteria.</div>`}
      </div>
    `;
    const tbody = $("st-drv-tbody");
    if (tbody) {
      for (const d of drives) {
        const tr = document.createElement("tr");
        tr.innerHTML = `
          <td><strong>${PM.escapeHtml(d.company_name)}</strong></td>
          <td>${PM.escapeHtml(d.drive_name)}<div style="font-size:0.78rem;color:var(--slate-500);">${PM.escapeHtml(d.jd_title)}</div></td>
          <td>${PM.escapeHtml(d.package_ctc || d.internship_stipend || "-")}</td>
          <td>${PM.formatDate(d.application_deadline)}</td>
          <td>${d.application ? `<span class="${PM.badgeClass(d.application.status)}">${PM.escapeHtml(d.application.status)}</span>` : '<span class="badge badge-green">Eligible</span>'}</td>
          <td style="white-space:nowrap;"></td>
        `;
        const viewBtn = document.createElement("button");
        viewBtn.className = "btn btn-secondary btn-sm";
        viewBtn.textContent = "View JD";
        viewBtn.addEventListener("click", () => viewStudentDrive(d.id));
        tr.lastElementChild.append(viewBtn);

        if (!d.application && d.status === "published") {
          const applyBtn = document.createElement("button");
          applyBtn.className = "btn btn-primary btn-sm";
          applyBtn.textContent = "Apply";
          applyBtn.style.marginLeft = "6px";
          applyBtn.addEventListener("click", () => openApplyDocumentsModal(d));
          tr.lastElementChild.append(applyBtn);
        }
        tbody.appendChild(tr);
      }
    }
  }

  function acceptForType(fileType) {
    if (fileType === "pdf") return ".pdf";
    if (fileType === "word") return ".doc,.docx";
    if (fileType === "csv") return ".csv";
    if (fileType === "image") return ".png,.jpg,.jpeg,.webp";
    return "*";
  }

  function openApplyDocumentsModal(drive) {
    const reqDocs = [...(drive.required_documents || [])];
    const hasResumeOrAts = reqDocs.some(
      (r) => String(r.field_name || "").toLowerCase().includes("resume") || r.use_for_ats
    );
    if (!hasResumeOrAts) {
      reqDocs.unshift({
        field_name: "Resume",
        file_type: "pdf",
        required: true,
        use_for_ats: true,
      });
    }
    const form = document.createElement("form");
    form.innerHTML = `
      <div id="apply-doc-err" class="alert alert-error hidden"></div>
      <p style="margin-top:0;font-size:0.88rem;color:var(--slate-600);">
        Upload your resume and required documents for <strong>${PM.escapeHtml(drive.drive_name)}</strong> before <strong>${PM.escapeHtml(drive.application_deadline || "deadline")}</strong>. Your uploaded resume for this job will be used for ATS screening &amp; candidate selection.
      </p>
      ${reqDocs.map((req, idx) => `
        <div class="form-group">
          <label>${PM.escapeHtml(req.field_name)} (${PM.escapeHtml(req.file_type.toUpperCase())}${req.field_name === "Resume" && !hasResumeOrAts ? " / DOCX" : ""}) ${req.use_for_ats ? '<span class="badge badge-blue">Used for ATS</span>' : ""} ${req.required ? '<span class="req">*</span>' : ""}</label>
          <input type="file" data-doc-idx="${idx}" data-field-name="${PM.escapeHtml(req.field_name)}" accept="${req.field_name === "Resume" && !hasResumeOrAts ? ".pdf,.docx" : acceptForType(req.file_type)}" ${req.required ? "required" : ""}>
        </div>
      `).join("")}
    `;
    PM.openModal(`Apply: ${drive.company_name} — ${drive.drive_name}`, form, [
      { label: "Cancel", className: "btn btn-secondary", onClick: PM.closeModal },
      {
        label: "Submit Application & Documents",
        className: "btn btn-primary",
        onClick: async (btn) => {
          const errEl = form.querySelector("#apply-doc-err");
          errEl.classList.add("hidden");
          const fd = new FormData();
          form.querySelectorAll("input[type='file']").forEach((inp) => {
            if (inp.files.length > 0) {
              fd.append(`doc_${inp.dataset.fieldName}`, inp.files[0]);
            }
          });
          btn.disabled = true;
          try {
            await PM.request(`/api/student/drives/${drive.id}/apply`, { method: "POST", body: fd });
            PM.toast("Application & documents submitted!", "success");
            PM.closeModal();
            await renderSection(true);
          } catch (err) {
            errEl.textContent = err.message;
            errEl.classList.remove("hidden");
          } finally {
            btn.disabled = false;
          }
        },
      },
    ]);
  }

  async function viewStudentDrive(driveId) {
    const { drive } = await PM.request(`/api/student/drives/${driveId}`);
    const reqDocs = drive.required_documents || drive.jd?.required_documents || [];
    const div = document.createElement("div");
    div.innerHTML = `
      <p><strong>Company:</strong> ${PM.escapeHtml(drive.company_name)} &middot; <strong>Role:</strong> ${PM.escapeHtml(drive.job_role)}</p>
      <p><strong>Submission Deadline:</strong> ${PM.escapeHtml(drive.application_deadline || "TBA")} &middot; <strong>Drive Date &amp; Time:</strong> ${PM.escapeHtml(drive.drive_date || "TBA")} ${PM.escapeHtml(drive.reporting_time || "")} &middot; <strong>Venue / Link:</strong> ${PM.escapeHtml(drive.venue_or_link || "TBA")}</p>
      ${reqDocs.length ? `<p><strong>Required Student Documents:</strong> ${reqDocs.map((d) => `${PM.escapeHtml(d.field_name)} (${PM.escapeHtml(d.file_type)}${d.use_for_ats ? ", ATS" : ""})`).join(", ")}</p>` : ""}
      <div id="st-jd-html"></div>
      <h4>Documents</h4>
      ${(drive.documents || []).map((doc) => `<div><a href="/api/student/documents/${doc.id}/download">${PM.escapeHtml(doc.title)} (${PM.escapeHtml(doc.file_name)})</a></div>`).join("") || "<p>None</p>"}
    `;
    div.querySelector("#st-jd-html").innerHTML = drive.jd?.description_html || `<p>${PM.escapeHtml(drive.jd?.description_text || "")}</p>`;
    PM.openModal(drive.drive_name, div);
  }

  async function renderApplications(container) {
    const { applications } = await PM.request("/api/student/applications");
    container.innerHTML = `
      <div class="card">
        <h3 class="card-title" style="margin-bottom:12px;">My Applications, Schedules &amp; Private AI Feedback</h3>
        ${applications.map((a) => `
          <div style="border:1px solid var(--slate-200);border-radius:8px;padding:14px;margin-bottom:14px;">
            <div style="display:flex;justify-content:space-between;flex-wrap:wrap;gap:8px;">
              <div><strong>${PM.escapeHtml(a.company_name)} — ${PM.escapeHtml(a.drive_name)}</strong> (${PM.escapeHtml(a.jd_title)})</div>
              <span class="${PM.badgeClass(a.status)}">${PM.escapeHtml(a.status)}</span>
            </div>
            ${a.ai_assessment ? `
              <div style="margin-top:10px;background:var(--slate-50);padding:10px;border-radius:6px;">
                <p style="margin:0 0 6px;"><strong>ATS Compatibility Score:</strong> ${a.ai_assessment.ats_score}% <small style="color:var(--slate-500);">(Compatibility assessment, not selection probability)</small></p>
                <p style="margin:0 0 4px;"><strong>Matching Skills:</strong> ${PM.escapeHtml((a.ai_assessment.matching_skills || []).join(", ") || "-")}</p>
                <p style="margin:0 0 4px;"><strong>Missing Skills:</strong> ${PM.escapeHtml((a.ai_assessment.missing_skills || []).join(", ") || "-")}</p>
                <p style="margin:0;"><strong>Recommendations:</strong> ${PM.escapeHtml((a.ai_assessment.recommendations || []).join("; ") || "-")}</p>
              </div>` : ""}
            ${a.rounds?.length ? `
              <div style="margin-top:10px;">
                <strong>Round Schedules:</strong>
                ${a.rounds.map((r) => `<div>#${r.display_order} ${PM.escapeHtml(r.title)} — ${PM.escapeHtml(r.round_date || "TBA")} ${PM.escapeHtml(r.start_time || "")} (${PM.escapeHtml(r.venue || "TBA")})</div>`).join("")}
              </div>` : ""}
            ${["admin_shortlisted", "selected", "offer_received", "offer_accepted", "joined"].includes(a.status) ? `
              <div style="margin-top:10px;">
                <button class="btn btn-primary btn-sm st-prep-btn" data-did="${PM.escapeHtml(a.drive_id)}">Generate / View Interview Prep</button>
              </div>` : ""}
          </div>`).join("") || '<div class="empty-state">You have not applied to any placement drives yet.</div>'}
      </div>
    `;
    container.querySelectorAll(".st-prep-btn").forEach((b) => {
      b.addEventListener("click", async () => {
        b.disabled = true;
        try {
          const { interview_prep } = await PM.request(`/api/student/drives/${b.dataset.did}/interview-prep`, { method: "POST" });
          const div = document.createElement("div");
          div.innerHTML = `
            <h4>Technical Questions</h4><ul>${(interview_prep.technical_questions || []).map((q) => `<li>${PM.escapeHtml(q)}</li>`).join("")}</ul>
            <h4>Project-Based Questions</h4><ul>${(interview_prep.project_questions || []).map((q) => `<li>${PM.escapeHtml(q)}</li>`).join("")}</ul>
            <h4>HR Questions</h4><ul>${(interview_prep.hr_questions || []).map((q) => `<li>${PM.escapeHtml(q)}</li>`).join("")}</ul>
          `;
          PM.openModal("AI Interview Preparation Plan", div);
        } catch (err) { PM.toast(err.message, "error"); }
        finally { b.disabled = false; }
      });
    });
  }

  async function renderRecommendations(container) {
    container.innerHTML = `<div class="card"><button id="st-load-recs" class="btn btn-primary">Run AI Career Recommendations (Eligible Open Drives)</button><div id="st-recs-out" style="margin-top:16px;"></div></div>`;
    $("st-load-recs").addEventListener("click", async (e) => {
      e.target.disabled = true;
      try {
        const { recommendations } = await PM.request("/api/student/recommendations");
        $("st-recs-out").innerHTML = recommendations.length
          ? recommendations.map((r) => `
            <div style="border:1px solid var(--slate-200);border-radius:8px;padding:12px;margin-bottom:10px;">
              <strong>${PM.escapeHtml(r.company_name)} — ${PM.escapeHtml(r.drive_name)} (${r.compatibility_score}% Match)</strong>
              <p>${PM.escapeHtml(r.reason)}</p>
              <p><small>Skill Gaps: ${PM.escapeHtml((r.skill_gaps || []).join(", ") || "None")}</small></p>
            </div>`).join("")
          : '<div class="empty-state">No open eligible drives to recommend right now.</div>';
      } catch (err) {
        PM.toast(err.message, "error");
      } finally {
        e.target.disabled = false;
      }
    });
  }

  function renderOffers(container) {
    const offers = state.dash.offers || [];
    const notifs = state.dash.notifications || [];
    container.innerHTML = `
      <div class="card">
        <h3 class="card-title" style="margin-bottom:12px;">Official Selection &amp; Offers</h3>
        ${offers.length ? `
          <div class="table-wrap"><table>
            <thead><tr><th>Company</th><th>Role</th><th>Type</th><th>CTC</th><th>Status</th></tr></thead>
            <tbody>${offers.map((o) => `<tr><td>${PM.escapeHtml(o.company_name)}</td><td>${PM.escapeHtml(o.job_role)}</td><td>${PM.escapeHtml(o.employment_type)}</td><td>${o.ctc_lpa ? `${o.ctc_lpa} LPA` : "-"}</td><td><span class="${PM.badgeClass(o.offer_status)}">${PM.escapeHtml(o.offer_status)}</span></td></tr>`).join("")}</tbody>
          </table></div>
        ` : `<div class="empty-state">No official offers published yet.</div>`}
      </div>
      <div class="card">
        <h3 class="card-title" style="margin-bottom:12px;">Notifications</h3>
        ${notifs.map((n) => `
          <div style="padding:10px 0;border-bottom:1px solid var(--slate-200);display:flex;justify-content:space-between;align-items:center;">
            <div><strong>${PM.escapeHtml(n.title)}</strong><div>${PM.escapeHtml(n.message)}</div></div>
            ${!n.is_read ? `<button class="btn btn-secondary btn-sm st-read-notif" data-nid="${PM.escapeHtml(n.id)}">Mark Read</button>` : '<span class="badge badge-slate">Read</span>'}
          </div>`).join("") || '<div class="empty-state">No notifications.</div>'}
      </div>
    `;
    container.querySelectorAll(".st-read-notif").forEach((b) => {
      b.addEventListener("click", async () => {
        await PM.request(`/api/student/notifications/${b.dataset.nid}/read`, { method: "POST" });
        await renderSection(true);
      });
    });
  }

  document.addEventListener("DOMContentLoaded", init);
})();
