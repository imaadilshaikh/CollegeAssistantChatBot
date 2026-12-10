/**
 * static/js/admin.js - Admin Dashboard controller.
 * Uses JHApi for authenticated requests, formats timestamps in IST (Asia/Kolkata),
 * and manages dashboard state, PDF uploads, and background PYQP sync.
 */
(() => {
  const TOKEN_KEY = "jh_admin_token";
  const loginView = document.getElementById("loginView");
  const dashView = document.getElementById("dashView");
  const logoutBtn = document.getElementById("logoutBtn");
  const loginError = document.getElementById("loginError");
  const syncBtn = document.getElementById("syncBtn");
  const selectAllQuestions = document.getElementById("selectAllQuestions");
  const deleteQuestionsBtn = document.getElementById("deleteQuestionsBtn");

  function esc(str) {
    return String(str || "")
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;");
  }

  function fmtIst(iso) {
    if (!iso) return "-";
    const d = new Date(iso);
    if (Number.isNaN(d.getTime())) return String(iso).slice(0, 16).replace("T", " ");
    return d.toLocaleString("en-IN", {
      timeZone: "Asia/Kolkata",
      day: "2-digit",
      month: "short",
      year: "numeric",
      hour: "2-digit",
      minute: "2-digit",
      hour12: true,
    });
  }

  function authHeaders(extra = {}) {
    const token = localStorage.getItem(TOKEN_KEY) || "";
    return { ...extra, Authorization: "Bearer " + token };
  }

  function showLogin() {
    loginView.classList.remove("hidden");
    dashView.classList.add("hidden");
    logoutBtn.classList.add("hidden");
  }

  async function loadDashboard() {
    const token = localStorage.getItem(TOKEN_KEY);
    if (!token) {
      showLogin();
      return;
    }

    try {
      const data = await window.JHApi.requestJson("/api/admin/dashboard", {
        headers: authHeaders(),
      });
      loginView.classList.add("hidden");
      dashView.classList.remove("hidden");
      logoutBtn.classList.remove("hidden");

      const ds = data.dataset || {};
      const an = data.analytics || {};
      document.getElementById("statsGrid").innerHTML = `
        <div class="stat-card"><div class="lbl">Knowledge Chunks</div><div class="val">${ds.total_chunks || 0}</div></div>
        <div class="stat-card"><div class="lbl">Pages &amp; PDFs</div><div class="val">${ds.unique_pages || 0}</div></div>
        <div class="stat-card"><div class="lbl">Chat Sessions</div><div class="val">${an.total_sessions || 0}</div></div>
        <div class="stat-card"><div class="lbl">Questions Asked</div><div class="val">${an.total_questions || 0}</div></div>
        <div class="stat-card"><div class="lbl">Helpful (👍)</div><div class="val">${an.thumbs_up || 0}</div></div>
        <div class="stat-card"><div class="lbl">Needs Fix (👎)</div><div class="val">${an.thumbs_down || 0}</div></div>
        <div class="stat-card"><div class="lbl">Database</div><div class="val" style="font-size:0.95rem;">${esc(ds.db_mode || "SQLite")}</div></div>
      `;

      const fbRows = (an.recent_feedback || [])
        .map(
          (f) => `
          <tr>
            <td>${f.rating > 0 ? "👍" : "👎"}</td>
            <td>${esc(f.category || "-")}</td>
            <td>${esc(f.question)}</td>
            <td>${esc((f.answer || "").slice(0, 140))}...</td>
          </tr>
        `
        )
        .join("");
      document.getElementById("feedbackBody").innerHTML =
        fbRows || '<tr><td colspan="4">No feedback yet.</td></tr>';

      const qRows = (an.recent_questions || [])
        .map(
          (q) => `
          <tr>
            <td><input type="checkbox" class="q-check" value="${Number(q.id)}" aria-label="Select question" /></td>
            <td>${esc(q.question)}</td>
            <td>${esc(q.session_title || "-")}</td>
            <td>${esc(fmtIst(q.created_at))}</td>
          </tr>
        `
        )
        .join("");
      document.getElementById("questionsBody").innerHTML =
        qRows || '<tr><td colspan="4">No questions yet.</td></tr>';
      if (selectAllQuestions) selectAllQuestions.checked = false;
      updateDeleteBtnState();

      const eRows = (data.enquiries || [])
        .map(
          (e) => `
          <tr>
            <td>${esc(e.name)}</td>
            <td>${esc(e.email || "-")}</td>
            <td>${esc(e.topic)}</td>
            <td>${esc(e.question)}</td>
          </tr>
        `
        )
        .join("");
      document.getElementById("enquiriesBody").innerHTML =
        eRows || '<tr><td colspan="4">No enquiries logged.</td></tr>';
    } catch {
      localStorage.removeItem(TOKEN_KEY);
      showLogin();
    }
  }

  document.getElementById("loginForm").addEventListener("submit", async (e) => {
    e.preventDefault();
    loginError.classList.add("hidden");
    const username = document.getElementById("adminUser").value.trim();
    const password = document.getElementById("adminPass").value;
    try {
      const data = await window.JHApi.requestJson("/api/admin/login", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ username, password }),
      });
      localStorage.setItem(TOKEN_KEY, data.token);
      function updateDeleteBtnState() {
    if (!deleteQuestionsBtn) return;
    const checked = document.querySelectorAll(".q-check:checked").length;
    deleteQuestionsBtn.disabled = checked === 0;
    deleteQuestionsBtn.textContent = checked > 0 ? `Delete Selected (${checked})` : "Delete Selected";
  }

  document.getElementById("questionsBody").addEventListener("change", (e) => {
    if (e.target && e.target.classList.contains("q-check")) {
      const all = document.querySelectorAll(".q-check");
      const checked = document.querySelectorAll(".q-check:checked");
      if (selectAllQuestions) {
        selectAllQuestions.checked = all.length > 0 && checked.length === all.length;
      }
      updateDeleteBtnState();
    }
  });

  if (selectAllQuestions) {
    selectAllQuestions.addEventListener("change", () => {
      document.querySelectorAll(".q-check").forEach((cb) => {
        cb.checked = selectAllQuestions.checked;
      });
      updateDeleteBtnState();
    });
  }

  if (deleteQuestionsBtn) {
    deleteQuestionsBtn.addEventListener("click", async () => {
      const ids = Array.from(document.querySelectorAll(".q-check:checked"))
        .map((cb) => Number(cb.value))
        .filter((n) => Number.isInteger(n) && n > 0);
      if (!ids.length) return;
      if (!confirm(`Delete ${ids.length} selected question(s) permanently from Admin Panel?`)) return;
      deleteQuestionsBtn.disabled = true;
      try {
        await window.JHApi.requestJson("/api/admin/delete-questions", {
          method: "POST",
          headers: authHeaders({ "Content-Type": "application/json" }),
          body: JSON.stringify({ ids }),
        });
        await loadDashboard();
      } catch (err) {
        alert("Delete failed: " + (err.message || "Unknown error"));
        updateDeleteBtnState();
      }
    });
  }

  loadDashboard();
    } catch (err) {
      loginError.textContent = err.message || "Login failed";
      loginError.classList.remove("hidden");
    }
  });

  logoutBtn.addEventListener("click", async () => {
    const token = localStorage.getItem(TOKEN_KEY);
    if (token) {
      await window.JHApi.requestJson("/api/admin/logout", {
        method: "POST",
        headers: authHeaders(),
      }).catch(() => {});
    }
    localStorage.removeItem(TOKEN_KEY);
    function updateDeleteBtnState() {
    if (!deleteQuestionsBtn) return;
    const checked = document.querySelectorAll(".q-check:checked").length;
    deleteQuestionsBtn.disabled = checked === 0;
    deleteQuestionsBtn.textContent = checked > 0 ? `Delete Selected (${checked})` : "Delete Selected";
  }

  document.getElementById("questionsBody").addEventListener("change", (e) => {
    if (e.target && e.target.classList.contains("q-check")) {
      const all = document.querySelectorAll(".q-check");
      const checked = document.querySelectorAll(".q-check:checked");
      if (selectAllQuestions) {
        selectAllQuestions.checked = all.length > 0 && checked.length === all.length;
      }
      updateDeleteBtnState();
    }
  });

  if (selectAllQuestions) {
    selectAllQuestions.addEventListener("change", () => {
      document.querySelectorAll(".q-check").forEach((cb) => {
        cb.checked = selectAllQuestions.checked;
      });
      updateDeleteBtnState();
    });
  }

  if (deleteQuestionsBtn) {
    deleteQuestionsBtn.addEventListener("click", async () => {
      const ids = Array.from(document.querySelectorAll(".q-check:checked"))
        .map((cb) => Number(cb.value))
        .filter((n) => Number.isInteger(n) && n > 0);
      if (!ids.length) return;
      if (!confirm(`Delete ${ids.length} selected question(s) permanently from Admin Panel?`)) return;
      deleteQuestionsBtn.disabled = true;
      try {
        await window.JHApi.requestJson("/api/admin/delete-questions", {
          method: "POST",
          headers: authHeaders({ "Content-Type": "application/json" }),
          body: JSON.stringify({ ids }),
        });
        await loadDashboard();
      } catch (err) {
        alert("Delete failed: " + (err.message || "Unknown error"));
        updateDeleteBtnState();
      }
    });
  }

  loadDashboard();
  });

  document.getElementById("uploadForm").addEventListener("submit", (e) => {
    e.preventDefault();
    const fileInput = document.getElementById("pdfFile");
    const statusEl = document.getElementById("uploadStatus");
    const file = fileInput.files[0];
    if (!file) return;
    statusEl.textContent = "Uploading and extracting PDF text...";

    const reader = new FileReader();
    reader.onload = async () => {
      const b64 = String(reader.result).split(",")[1] || "";
      try {
        const data = await window.JHApi.requestJson("/api/admin/upload-pdf", {
          method: "POST",
          headers: authHeaders({ "Content-Type": "application/json" }),
          body: JSON.stringify({
            filename: file.name,
            category: document.getElementById("pdfCategory").value,
            data_base64: b64,
          }),
        });
        statusEl.textContent = `Uploaded "${data.title}" (${data.added_chunks} chunks added, total ${data.total_chunks}).`;
        fileInput.value = "";
        function updateDeleteBtnState() {
    if (!deleteQuestionsBtn) return;
    const checked = document.querySelectorAll(".q-check:checked").length;
    deleteQuestionsBtn.disabled = checked === 0;
    deleteQuestionsBtn.textContent = checked > 0 ? `Delete Selected (${checked})` : "Delete Selected";
  }

  document.getElementById("questionsBody").addEventListener("change", (e) => {
    if (e.target && e.target.classList.contains("q-check")) {
      const all = document.querySelectorAll(".q-check");
      const checked = document.querySelectorAll(".q-check:checked");
      if (selectAllQuestions) {
        selectAllQuestions.checked = all.length > 0 && checked.length === all.length;
      }
      updateDeleteBtnState();
    }
  });

  if (selectAllQuestions) {
    selectAllQuestions.addEventListener("change", () => {
      document.querySelectorAll(".q-check").forEach((cb) => {
        cb.checked = selectAllQuestions.checked;
      });
      updateDeleteBtnState();
    });
  }

  if (deleteQuestionsBtn) {
    deleteQuestionsBtn.addEventListener("click", async () => {
      const ids = Array.from(document.querySelectorAll(".q-check:checked"))
        .map((cb) => Number(cb.value))
        .filter((n) => Number.isInteger(n) && n > 0);
      if (!ids.length) return;
      if (!confirm(`Delete ${ids.length} selected question(s) permanently from Admin Panel?`)) return;
      deleteQuestionsBtn.disabled = true;
      try {
        await window.JHApi.requestJson("/api/admin/delete-questions", {
          method: "POST",
          headers: authHeaders({ "Content-Type": "application/json" }),
          body: JSON.stringify({ ids }),
        });
        await loadDashboard();
      } catch (err) {
        alert("Delete failed: " + (err.message || "Unknown error"));
        updateDeleteBtnState();
      }
    });
  }

  loadDashboard();
      } catch (err) {
        statusEl.textContent = "Error: " + (err.message || "Upload failed");
      }
    };
    reader.readAsDataURL(file);
  });

  if (syncBtn) {
    syncBtn.addEventListener("click", async () => {
      const statusEl = document.getElementById("syncStatus");
      syncBtn.disabled = true;
      statusEl.textContent = "Starting sync...";
      try {
        const data = await window.JHApi.requestJson("/api/admin/sync", {
          method: "POST",
          headers: authHeaders(),
        });
        statusEl.textContent = data.message || "Running...";

        const poll = setInterval(async () => {
          try {
            const sData = await window.JHApi.requestJson("/api/admin/sync-status", {
              headers: authHeaders(),
            });
            statusEl.textContent = sData.message || sData.status;
            if (sData.status !== "running") {
              clearInterval(poll);
              syncBtn.disabled = false;
              if (sData.status === "done") loadDashboard();
            }
          } catch (err) {
            clearInterval(poll);
            syncBtn.disabled = false;
            statusEl.textContent = "Sync status error: " + err.message;
          }
        }, 2500);
      } catch (err) {
        syncBtn.disabled = false;
        statusEl.textContent = "Sync error: " + err.message;
      }
    });
  }

  function updateDeleteBtnState() {
    if (!deleteQuestionsBtn) return;
    const checked = document.querySelectorAll(".q-check:checked").length;
    deleteQuestionsBtn.disabled = checked === 0;
    deleteQuestionsBtn.textContent = checked > 0 ? `Delete Selected (${checked})` : "Delete Selected";
  }

  document.getElementById("questionsBody").addEventListener("change", (e) => {
    if (e.target && e.target.classList.contains("q-check")) {
      const all = document.querySelectorAll(".q-check");
      const checked = document.querySelectorAll(".q-check:checked");
      if (selectAllQuestions) {
        selectAllQuestions.checked = all.length > 0 && checked.length === all.length;
      }
      updateDeleteBtnState();
    }
  });

  if (selectAllQuestions) {
    selectAllQuestions.addEventListener("change", () => {
      document.querySelectorAll(".q-check").forEach((cb) => {
        cb.checked = selectAllQuestions.checked;
      });
      updateDeleteBtnState();
    });
  }

  if (deleteQuestionsBtn) {
    deleteQuestionsBtn.addEventListener("click", async () => {
      const ids = Array.from(document.querySelectorAll(".q-check:checked"))
        .map((cb) => Number(cb.value))
        .filter((n) => Number.isInteger(n) && n > 0);
      if (!ids.length) return;
      if (!confirm(`Delete ${ids.length} selected question(s) permanently from Admin Panel?`)) return;
      deleteQuestionsBtn.disabled = true;
      try {
        await window.JHApi.requestJson("/api/admin/delete-questions", {
          method: "POST",
          headers: authHeaders({ "Content-Type": "application/json" }),
          body: JSON.stringify({ ids }),
        });
        await loadDashboard();
      } catch (err) {
        alert("Delete failed: " + (err.message || "Unknown error"));
        updateDeleteBtnState();
      }
    });
  }

  loadDashboard();
})();
