/** Shared PlaceMind API client, CSRF handling, safe DOM helpers, and pagination. */

window.PlaceMind = (() => {
  let csrfToken =
    document.querySelector('meta[name="csrf-token"]')?.getAttribute("content") || "";
  const inflightGets = new Map();

  function setCsrf(token) {
    if (token) csrfToken = token;
  }

  async function request(url, options = {}) {
    const opts = { ...options };
    const method = (opts.method || "GET").toUpperCase();
    opts.headers = { ...(opts.headers || {}) };
    opts.credentials = "same-origin";

    if (method === "GET" && !opts.noDedup && inflightGets.has(url)) {
      return inflightGets.get(url);
    }

    if (["POST", "PUT", "PATCH", "DELETE"].includes(method)) {
      if (!csrfToken) {
        const res = await fetch("/api/auth/csrf", { credentials: "same-origin" });
        const d = await res.json();
        csrfToken = d.csrf_token || "";
      }
      opts.headers["X-CSRF-Token"] = csrfToken;
    }

    if (opts.body && !(opts.body instanceof FormData) && typeof opts.body !== "string") {
      opts.headers["Content-Type"] = "application/json";
      opts.body = JSON.stringify(opts.body);
    }

    const execPromise = (async () => {
      const resp = await fetch(url, opts);
      const contentType = resp.headers.get("content-type") || "";
      if (!contentType.includes("application/json")) {
        if (!resp.ok) throw new Error(`Request failed (${resp.status})`);
        return resp;
      }

      const data = await resp.json();
      if (data && data.csrf_token) setCsrf(data.csrf_token);
      if (!resp.ok) {
        const err = new Error(data.error || `Request failed (${resp.status})`);
        err.status = resp.status;
        err.data = data;
        throw err;
      }
      return data;
    })();

    if (method === "GET" && !opts.noDedup) {
      inflightGets.set(url, execPromise);
      try {
        return await execPromise;
      } finally {
        inflightGets.delete(url);
      }
    }
    return execPromise;
  }

  function toast(message, type = "info") {
    let stack = document.getElementById("pm-toast-stack");
    if (!stack) {
      stack = document.createElement("div");
      stack.id = "pm-toast-stack";
      stack.className = "toast-stack";
      document.body.appendChild(stack);
    }
    const item = document.createElement("div");
    item.className = `toast ${type}`;
    item.textContent = message;
    stack.appendChild(item);
    setTimeout(() => item.remove(), 4000);
  }

  function escapeHtml(val) {
    const div = document.createElement("div");
    div.textContent = val == null ? "" : String(val);
    return div.innerHTML;
  }

  function badgeClass(status) {
    const s = String(status || "").toLowerCase();
    if (
      ["active", "published", "admin_shortlisted", "selected", "offer_accepted", "joined", "completed"].includes(
        s
      )
    ) {
      return "badge badge-green";
    }
    if (["draft", "applied", "under_screening", "ai_shortlist_recommended", "offer_received"].includes(s)) {
      return "badge badge-blue";
    }
    if (["unpublished", "applications_closed", "queued", "running", "partial_failure"].includes(s)) {
      return "badge badge-amber";
    }
    if (["archived", "cancelled", "not_shortlisted", "offer_declined", "withdrawn", "failed"].includes(s)) {
      return "badge badge-red";
    }
    return "badge badge-slate";
  }

  function openModal(title, bodyEl, footerButtons = []) {
    closeModal();
    const backdrop = document.createElement("div");
    backdrop.id = "pm-modal-backdrop";
    backdrop.className = "modal-backdrop";

    const modal = document.createElement("div");
    modal.className = "modal";

    const header = document.createElement("div");
    header.className = "modal-header";
    const h3 = document.createElement("h3");
    h3.className = "card-title";
    h3.textContent = title;
    const closeBtn = document.createElement("button");
    closeBtn.type = "button";
    closeBtn.className = "btn btn-secondary btn-sm";
    closeBtn.textContent = "Close";
    closeBtn.addEventListener("click", closeModal);
    header.append(h3, closeBtn);

    const body = document.createElement("div");
    body.className = "modal-body";
    if (typeof bodyEl === "string") {
      body.innerHTML = bodyEl;
    } else {
      body.appendChild(bodyEl);
    }

    modal.append(header, body);

    if (footerButtons.length > 0) {
      const footer = document.createElement("div");
      footer.className = "modal-footer";
      for (const btnCfg of footerButtons) {
        const b = document.createElement("button");
        b.type = "button";
        b.className = btnCfg.className || "btn btn-secondary";
        b.textContent = btnCfg.label;
        b.addEventListener("click", () => btnCfg.onClick(b, modal));
        footer.appendChild(b);
      }
      modal.appendChild(footer);
    }

    backdrop.appendChild(modal);
    document.body.appendChild(backdrop);
    return modal;
  }

  function closeModal() {
    document.getElementById("pm-modal-backdrop")?.remove();
  }

  function confirmAction(title, message, onConfirm) {
    const p = document.createElement("p");
    p.textContent = message;
    openModal(title, p, [
      { label: "Cancel", className: "btn btn-secondary", onClick: closeModal },
      {
        label: "Confirm",
        className: "btn btn-danger",
        onClick: async (btn) => {
          btn.disabled = true;
          try {
            await onConfirm();
            closeModal();
          } finally {
            btn.disabled = false;
          }
        },
      },
    ]);
  }

  function formatDate(iso) {
    if (!iso) return "-";
    return String(iso).slice(0, 10);
  }

  return {
    request,
    setCsrf,
    toast,
    escapeHtml,
    badgeClass,
    openModal,
    closeModal,
    confirmAction,
    formatDate,
  };
})();
