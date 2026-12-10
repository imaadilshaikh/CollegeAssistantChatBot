(() => {
  // ---------- 0-100% Preloader ----------
  const preloader = document.getElementById("preloader");
  const preloaderCount = document.getElementById("preloaderCount");
  const preloaderBar = document.getElementById("preloaderBar");
  if (preloader && preloaderCount && preloaderBar) {
    const reduced = window.matchMedia && window.matchMedia("(prefers-reduced-motion: reduce)").matches;
    if (reduced) {
      preloader.remove();
    } else {
      const duration = 1050;
      const start = performance.now();
      const step = (now) => {
        const t = Math.min(1, (now - start) / duration);
        // Ease-out cubic
        const eased = 1 - Math.pow(1 - t, 3);
        const pct = Math.round(eased * 100);
        preloaderCount.textContent = `${pct}%`;
        preloaderBar.style.width = `${pct}%`;
        if (t < 1) {
          requestAnimationFrame(step);
        } else {
          setTimeout(() => {
            preloader.classList.add("done");
            setTimeout(() => preloader.remove(), 480);
          }, 120);
        }
      };
      requestAnimationFrame(step);
    }
  }

  const THEME_KEY = "jh_theme";
  const SESSION_KEY = "jh_session_id";

  let sessionId = (window.JHState && window.JHState.get().sessionId) || localStorage.getItem(SESSION_KEY);
  if (!sessionId) {
    sessionId = "user_" + Math.random().toString(36).slice(2, 10);
    if (window.JHState) window.JHState.setSessionId(sessionId);
    else localStorage.setItem(SESSION_KEY, sessionId);
  }

  const POPULAR_QUESTIONS = [
    "How can I apply for admission at Jamia Hamdard?",
    "What are the B.Pharm and Pharmacy courses and fees?",
    "Tell me about MBBS (HIMSR) and medical courses",
    "What scholarships and fee concessions are available?",
    "What hostel and library facilities are available?",
  ];

  const QUICK_TOPICS = [
    "Admissions",
    "Fees & Scholarships",
    "Examinations",
    "Previous Year Question Papers",
    "Hostel & Facilities",
  ];

  // DOM Elements
  const chatScroll = document.getElementById("chatScroll");
  const welcomeHero = document.getElementById("welcomeHero");
  const messagesList = document.getElementById("messagesList");
  const chatForm = document.getElementById("chatForm");
  const chatInput = document.getElementById("chatInput");
  const voiceBtn = document.getElementById("voiceBtn");
  const topicList = document.getElementById("topicList");
  const sessionListEl = document.getElementById("sessionList");
  const newChatBtn = document.getElementById("newChatBtn");
  const topicCountBadge = document.getElementById("topicCountBadge");
  const popularQuestionsEl = document.getElementById("popularQuestions");
  const faqCountLabel = document.getElementById("faqCountLabel");

  const themeToggleBtn = document.getElementById("themeToggleBtn");
  const themeIconSun = document.getElementById("themeIconSun");
  const themeIconMoon = document.getElementById("themeIconMoon");

  const sidebar = document.getElementById("sidebar");
  const sidebarBackdrop = document.getElementById("sidebarBackdrop");
  const mobileMenuBtn = document.getElementById("mobileMenuBtn");

  const browseFaqsBtn = document.getElementById("browseFaqsBtn");
  const faqModal = document.getElementById("faqModal");
  const faqSearchInput = document.getElementById("faqSearchInput");
  const faqCategorySelect = document.getElementById("faqCategorySelect");
  const faqModalList = document.getElementById("faqModalList");

  const contactOfficeBtn = document.getElementById("contactOfficeBtn");
  const eligibilityBtn = document.getElementById("eligibilityBtn");
  const eligibilityModal = document.getElementById("eligibilityModal");
  const eligForm = document.getElementById("eligForm");
  const eligResult = document.getElementById("eligResult");
  const enquiryModal = document.getElementById("enquiryModal");
  const enquiryForm = document.getElementById("enquiryForm");
  const enqQuestion = document.getElementById("enqQuestion");

  const exportChatBtn = document.getElementById("exportChatBtn");
  const clearChatBtn = document.getElementById("clearChatBtn");
  const toastEl = document.getElementById("toast");

  let allFaqs = [];
  let chatHistory = [];
  let isSending = false;

  // ---------- Toast ----------
  let toastTimer = null;
  function showToast(msg) {
    toastEl.textContent = msg;
    toastEl.classList.remove("hidden");
    clearTimeout(toastTimer);
    toastTimer = setTimeout(() => toastEl.classList.add("hidden"), 2800);
  }

  // ---------- Theme ----------
  function applyTheme(theme) {
    document.documentElement.setAttribute("data-theme", theme);
    const isDark = theme === "dark";
    themeIconSun.classList.toggle("hidden", isDark);
    themeIconMoon.classList.toggle("hidden", !isDark);
  }

  // Always open in light theme by default; user can toggle dark mode anytime
  localStorage.removeItem(THEME_KEY);
  applyTheme("light");

  themeToggleBtn.addEventListener("click", () => {
    const current = document.documentElement.getAttribute("data-theme");
    applyTheme(current === "dark" ? "light" : "dark");
  });

  // ---------- Mobile Sidebar ----------
  function toggleSidebar(open) {
    sidebar.classList.toggle("open", open);
    sidebarBackdrop.classList.toggle("hidden", !open);
  }

  mobileMenuBtn.addEventListener("click", () => {
    toggleSidebar(!sidebar.classList.contains("open"));
  });

  sidebarBackdrop.addEventListener("click", () => toggleSidebar(false));

  // ---------- Modals ----------
  function openModal(el) {
    el.classList.remove("hidden");
  }

  function closeModal(id) {
    document.getElementById(id)?.classList.add("hidden");
  }

  document.querySelectorAll("[data-close]").forEach((btn) => {
    btn.addEventListener("click", () => closeModal(btn.getAttribute("data-close")));
  });

  if (browseFaqsBtn) {
    browseFaqsBtn.addEventListener("click", () => {
      renderFaqModalList();
      openModal(faqModal);
      faqSearchInput.focus();
    });
  }

  contactOfficeBtn.addEventListener("click", () => {
    openModal(enquiryModal);
    enqQuestion.focus();
  });

  if (eligibilityBtn) {
    eligibilityBtn.addEventListener("click", () => {
      toggleSidebar(false);
      openModal(eligibilityModal);
      document.getElementById("eligPct")?.focus();
    });
  }

  if (eligForm) {
    eligForm.addEventListener("submit", async (e) => {
      e.preventDefault();
      const pct = parseFloat(document.getElementById("eligPct").value);
      const stream = document.getElementById("eligStream").value;
      eligResult.innerHTML = `<p style="color:var(--text-muted);text-align:center;padding:24px;">Checking Jamia Hamdard eligibility criteria...</p>`;
      try {
        const res = await fetch("/api/eligibility", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ percentage: pct, stream }),
        });
        const data = await res.json();
        if (!res.ok) throw new Error(data.error || "Failed to check eligibility");
        eligResult.innerHTML = renderMarkdown(data.answer || "");
      } catch (err) {
        eligResult.innerHTML = `<p style="color:var(--danger);padding:12px;">${escapeHtml(err.message)}</p>`;
      }
    });
  }

  document.addEventListener("keydown", (e) => {
    if (e.key === "Escape") {
      closeModal("faqModal");
      closeModal("enquiryModal");
      closeModal("eligibilityModal");
      toggleSidebar(false);
    }
  });

  async function refreshSessions() {
    try {
      const res = await fetch("/api/sessions");
      if (!res.ok) return;
      const data = await res.json();
      const sessions = data.sessions || [];
      sessionListEl.innerHTML = "";
      if (!sessions.length) {
        sessionListEl.innerHTML = `<span style="font-size:0.78rem;color:var(--text-muted);padding:4px 2px;">No saved chats yet.</span>`;
        return;
      }
      sessions.forEach((s) => {
        const item = document.createElement("div");
        item.className = `session-item${s.id === sessionId ? " active" : ""}`;
        item.innerHTML = `
          <span class="session-title" title="${escapeHtml(s.title)}">${escapeHtml(s.title)}</span>
          <button class="session-del" type="button" title="Delete chat" aria-label="Delete chat">✕</button>
        `;
        item.querySelector(".session-title").addEventListener("click", () => switchSession(s.id));
        item.querySelector(".session-del").addEventListener("click", async (e) => {
          e.stopPropagation();
          await fetch(`/api/memory?session_id=${encodeURIComponent(s.id)}`, { method: "DELETE" });
          if (s.id === sessionId) {
            await createNewSession();
          } else {
            refreshSessions();
          }
          showToast("Chat deleted");
        });
        sessionListEl.appendChild(item);
      });
    } catch {
      // Ignore network errors on session list
    }
  }

  async function switchSession(sid) {
    sessionId = sid;
    localStorage.setItem(SESSION_KEY, sessionId);
    try {
      const res = await fetch(`/api/memory?session_id=${encodeURIComponent(sessionId)}`);
      if (res.ok) {
        const data = await res.json();
        chatHistory = (data.messages || []).map((m) => ({
          role: m.role,
          text: m.text,
          category: m.category,
          score: m.score,
          confidence: m.confidence,
          time: m.created_at ? new Date(m.created_at).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" }) : "",
        }));
        saveHistory();
        renderMessages();
      }
    } catch {
      // Ignore
    }
    refreshSessions();
    toggleSidebar(false);
  }

  async function createNewSession() {
    try {
      const res = await fetch("/api/sessions", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ title: "New Chat" }),
      });
      if (res.ok) {
        const data = await res.json();
        sessionId = data.session.id;
        localStorage.setItem(SESSION_KEY, sessionId);
      }
    } catch {
      sessionId = "jh_" + Math.random().toString(36).slice(2, 10);
      localStorage.setItem(SESSION_KEY, sessionId);
    }
    chatHistory = [];
    saveHistory();
    renderMessages();
    refreshSessions();
    toggleSidebar(false);
  }

  newChatBtn.addEventListener("click", createNewSession);

  // ---------- Load FAQs & Topics ----------
  async function loadFaqs() {
    try {
      const res = await fetch("/api/faqs");
      if (!res.ok) throw new Error("Failed to load FAQs");
      const data = await res.json();
      allFaqs = data.faqs || [];
      const categories = data.categories || [];
      const counts = data.counts || {};

      if (faqCountLabel) {
        faqCountLabel.textContent = `${data.total.toLocaleString()} JH Records`;
      }
      const quickCats = QUICK_TOPICS.filter((c) => categories.includes(c));
      const displayTopics = quickCats.length ? quickCats : categories.slice(0, 5);
      topicCountBadge.textContent = String(displayTopics.length);

      // Sidebar topic chips (only top 5 key topics)
      topicList.innerHTML = "";
      displayTopics.forEach((cat) => {
        const btn = document.createElement("button");
        btn.type = "button";
        btn.className = "topic-chip";
        btn.innerHTML = `<span>${escapeHtml(cat)}</span><span class="count">${counts[cat] || 0}</span>`;
        btn.addEventListener("click", () => {
          faqCategorySelect.value = cat;
          faqSearchInput.value = "";
          renderFaqModalList();
          openModal(faqModal);
          toggleSidebar(false);
        });
        topicList.appendChild(btn);
      });

      // Populate FAQ modal category filter
      faqCategorySelect.innerHTML = '<option value="All">All Categories</option>';
      categories.forEach((cat) => {
        const opt = document.createElement("option");
        opt.value = cat;
        opt.textContent = `${cat} (${counts[cat] || 0})`;
        faqCategorySelect.appendChild(opt);
      });

      // Popular questions
      popularQuestionsEl.innerHTML = "";
      POPULAR_QUESTIONS.forEach((q) => {
        const btn = document.createElement("button");
        btn.type = "button";
        btn.className = "popular-btn";
        btn.textContent = q;
        btn.addEventListener("click", () => {
          toggleSidebar(false);
          sendQuestion(q);
        });
        popularQuestionsEl.appendChild(btn);
      });
    } catch {
      if (faqCountLabel) faqCountLabel.textContent = "Offline";
      showToast("Could not connect to chatbot server.");
    }
  }

  async function renderFaqModalList() {
    const query = faqSearchInput.value.trim();
    const cat = faqCategorySelect.value;

    faqModalList.innerHTML = `<p style="color:var(--text-muted);text-align:center;padding:24px;">Loading...</p>`;
    let filtered = [];
    try {
      const params = new URLSearchParams();
      if (cat && cat !== "All") params.set("category", cat);
      if (query) params.set("q", query);
      const res = await fetch(`/api/faqs?${params.toString()}`);
      if (res.ok) {
        const data = await res.json();
        filtered = data.faqs || [];
      }
    } catch {
      filtered = [];
    }

    faqModalList.innerHTML = "";
    if (!filtered.length) {
      faqModalList.innerHTML = `<p style="color:var(--text-muted);text-align:center;padding:24px;">No matching FAQs found.</p>`;
      return;
    }

    filtered.forEach((item) => {
      const card = document.createElement("div");
      card.className = "faq-item";
      card.innerHTML = `
        <div class="faq-item-top">
          <span class="cat-badge">${escapeHtml(item.category)}</span>
          <button class="btn btn-outline btn-sm ask-from-faq" type="button">Ask in Chat</button>
        </div>
        <h3>${escapeHtml(item.question)}</h3>
        <p>${escapeHtml(item.answer)}</p>
      `;
      card.querySelector(".ask-from-faq").addEventListener("click", () => {
        closeModal("faqModal");
        sendQuestion(item.question);
      });
      faqModalList.appendChild(card);
    });
  }

  faqSearchInput.addEventListener("input", renderFaqModalList);
  faqCategorySelect.addEventListener("change", renderFaqModalList);

  // ---------- Chat Rendering ----------
  function escapeHtml(str) {
    return String(str)
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;");
  }

  function formatInline(escaped) {
    return escaped
      .replace(/\[([^\]]+)\]\((https?:\/\/[^\s)]+)\)/g, '<a href="$2" target="_blank" rel="noopener noreferrer">$1</a>')
      .replace(/(^|[\s(])(https?:\/\/[^\s<)]+)/g, '$1<a href="$2" target="_blank" rel="noopener noreferrer">$2</a>')
      .replace(/\*\*([^*]+)\*\*/g, "<strong>$1</strong>")
      .replace(/\*([^*]+)\*/g, "<em>$1</em>")
      .replace(/`([^`]+)`/g, "<code>$1</code>");
  }

  function renderMarkdown(text) {
    const lines = String(text || "").replace(/\r\n/g, "\n").split("\n");
    const out = [];
    let inUl = false;
    let inOl = false;

    const closeLists = () => {
      if (inUl) { out.push("</ul>"); inUl = false; }
      if (inOl) { out.push("</ol>"); inOl = false; }
    };

    for (const rawLine of lines) {
      const line = rawLine.trim();
      if (!line) {
        closeLists();
        continue;
      }
      if (/^---+$/.test(line)) {
        closeLists();
        out.push('<hr class="msg-hr" />');
        continue;
      }
      const hMatch = line.match(/^(#{1,4})\s+(.+)$/);
      if (hMatch) {
        closeLists();
        const level = Math.min(4, Math.max(3, hMatch[1].length));
        out.push(`<h${level} class="msg-heading">${formatInline(escapeHtml(hMatch[2]))}</h${level}>`);
        continue;
      }
      const ulMatch = line.match(/^[\*\-•]\s+(.+)$/);
      if (ulMatch) {
        if (inOl) { out.push("</ol>"); inOl = false; }
        if (!inUl) { out.push('<ul class="msg-list">'); inUl = true; }
        out.push(`<li>${formatInline(escapeHtml(ulMatch[1]))}</li>`);
        continue;
      }
      const olMatch = line.match(/^\d+\.\s+(.+)$/);
      if (olMatch) {
        if (inUl) { out.push("</ul>"); inUl = false; }
        if (!inOl) { out.push('<ol class="msg-list">'); inOl = true; }
        out.push(`<li>${formatInline(escapeHtml(olMatch[1]))}</li>`);
        continue;
      }
      closeLists();
      out.push(`<p class="msg-para">${formatInline(escapeHtml(line))}</p>`);
    }
    closeLists();
    return out.join("");
  }

  function saveHistory() {
    try {
      localStorage.setItem(STORAGE_KEY, JSON.stringify(chatHistory.slice(-60)));
    } catch {
      // Ignore storage quota errors
    }
  }

  function loadHistory() {
    try {
      const raw = localStorage.getItem(STORAGE_KEY);
      if (raw) {
        const parsed = JSON.parse(raw);
        if (Array.isArray(parsed)) {
          chatHistory = parsed;
        }
      }
    } catch {
      chatHistory = [];
    }
  }

  function scrollToBottom() {
    chatScroll.scrollTop = chatScroll.scrollHeight;
  }

  function renderMessages() {
    welcomeHero.classList.toggle("hidden", chatHistory.length > 0);
    messagesList.innerHTML = "";

    chatHistory.forEach((msg, index) => {
      const row = document.createElement("div");
      row.className = `msg-row ${msg.role}`;

      const avatar = document.createElement("div");
      avatar.className = `avatar ${msg.role}`;
      if (msg.role === "user") {
        avatar.textContent = "You";
      } else {
        avatar.innerHTML = '<svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M22 10v6M2 10l10-5 10 5-10 5z"/><path d="M6 12v5c3 3 9 3 12 0v-5"/></svg>';
      }

      const wrap = document.createElement("div");
      wrap.className = "bubble-wrap";

      const bubble = document.createElement("div");
      bubble.className = "bubble";

      if (msg.role === "bot") {
        const meta = document.createElement("div");
        meta.className = "bubble-meta";

        if (msg.category) {
          const cat = document.createElement("span");
          cat.className = "cat-badge";
          cat.textContent = msg.category;
          meta.appendChild(cat);
        }

        const conf = document.createElement("span");
        const pct = Math.round((msg.score || 0) * 100);
        if (msg.confidence === "high") {
          conf.className = "conf-badge conf-high";
          conf.textContent = `High Match · ${pct}%`;
        } else if (msg.confidence === "medium") {
          conf.className = "conf-badge conf-medium";
          conf.textContent = `Relevant Match · ${pct}%`;
        } else {
          conf.className = "conf-badge conf-none";
          conf.textContent = "Needs Office Help";
        }
        meta.appendChild(conf);
        bubble.appendChild(meta);
      }

      const body = document.createElement("div");
      body.className = "msg-body";
      if (msg.role === "bot") {
        body.innerHTML = renderMarkdown(msg.text);
      } else {
        body.textContent = msg.text;
      }
      bubble.appendChild(body);

      // Escalation box on fallback
      if (msg.role === "bot" && msg.confidence === "none" && msg.originalQuestion) {
        const fb = document.createElement("div");
        fb.className = "fallback-box";
        fb.innerHTML = `
          <span>Want a verified reply from the college office?</span>
          <button type="button" class="btn btn-outline btn-sm">Ask Office</button>
        `;
        fb.querySelector("button").addEventListener("click", () => {
          enqQuestion.value = msg.originalQuestion;
          openModal(enquiryModal);
        });
        bubble.appendChild(fb);
      }

      wrap.appendChild(bubble);

      // Actions row for bot messages
      if (msg.role === "bot") {
        const actions = document.createElement("div");
        actions.className = "bubble-actions";

        const timeSpan = document.createElement("span");
        timeSpan.textContent = msg.time || "";
        actions.appendChild(timeSpan);

        const copyBtn = document.createElement("button");
        copyBtn.type = "button";
        copyBtn.className = "mini-action";
        copyBtn.textContent = "Copy";
        copyBtn.addEventListener("click", async () => {
          try {
            await navigator.clipboard.writeText(msg.text);
            showToast("Answer copied to clipboard");
          } catch {
            showToast("Copy failed");
          }
        });
        actions.appendChild(copyBtn);

        const sendFb = async (rating) => {
          await fetch("/api/feedback", {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({
              session_id: sessionId,
              question: msg.originalQuestion || "",
              answer: msg.text,
              category: msg.category,
              rating,
            }),
          }).catch(() => {});
          showToast(rating > 0 ? "Thanks for the feedback!" : "Feedback noted — we'll improve this.");
        };

        const upBtn = document.createElement("button");
        upBtn.type = "button";
        upBtn.className = "mini-action";
        upBtn.textContent = "👍";
        upBtn.title = "Helpful";
        upBtn.addEventListener("click", () => sendFb(1));
        actions.appendChild(upBtn);

        const downBtn = document.createElement("button");
        downBtn.type = "button";
        downBtn.className = "mini-action";
        downBtn.textContent = "👎";
        downBtn.title = "Not helpful";
        downBtn.addEventListener("click", () => sendFb(-1));
        actions.appendChild(downBtn);

        wrap.appendChild(actions);

        // Show follow-up suggestions only on the latest bot message
        const isLast = index === chatHistory.length - 1;
        if (isLast && Array.isArray(msg.suggestions) && msg.suggestions.length > 0) {
          const sugRow = document.createElement("div");
          sugRow.className = "suggestions-row";
          msg.suggestions.forEach((sug) => {
            const chip = document.createElement("button");
            chip.type = "button";
            chip.className = "suggestion-chip";
            chip.textContent = sug;
            chip.addEventListener("click", () => sendQuestion(sug));
            sugRow.appendChild(chip);
          });
          wrap.appendChild(sugRow);
        }
      }

      row.appendChild(avatar);
      row.appendChild(wrap);
      messagesList.appendChild(row);
    });

    scrollToBottom();
  }

  function showTypingIndicator() {
    const row = document.createElement("div");
    row.id = "typingIndicator";
    row.className = "msg-row bot";
    row.innerHTML = `
      <div class="avatar bot"><svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M22 10v6M2 10l10-5 10 5-10 5z"/><path d="M6 12v5c3 3 9 3 12 0v-5"/></svg></div>
      <div class="bubble-wrap">
        <div class="bubble">
          <div class="typing-dots"><span></span><span></span><span></span></div>
        </div>
      </div>
    `;
    messagesList.appendChild(row);
    scrollToBottom();
  }

  function removeTypingIndicator() {
    document.getElementById("typingIndicator")?.remove();
  }

  async function sendQuestion(text) {
    const clean = text.trim();
    if (!clean || isSending) return;

    isSending = true;
    chatInput.value = "";
    const now = new Date().toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" });

    chatHistory.push({ role: "user", text: clean, time: now });
    saveHistory();
    renderMessages();
    showTypingIndicator();

    try {
      const res = await fetch("/api/chat", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ message: clean, session_id: sessionId }),
      });
      const data = await res.json();
      removeTypingIndicator();

      if (!res.ok) {
        throw new Error(data.error || "Server error");
      }

      chatHistory.push({
        role: "bot",
        text: data.answer,
        category: data.category,
        score: data.score,
        confidence: data.confidence,
        suggestions: data.suggestions || [],
        originalQuestion: clean,
        time: new Date().toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" }),
      });
      saveHistory();
      renderMessages();
      refreshSessions();
    } catch (err) {
      removeTypingIndicator();
      chatHistory.push({
        role: "bot",
        text: "Unable to reach the chatbot server right now. Please make sure server.py is running.",
        category: null,
        score: 0,
        confidence: "none",
        suggestions: [],
        time: now,
      });
      renderMessages();
    } finally {
      isSending = false;
      chatInput.focus();
    }
  }

  // ---------- Event Listeners ----------
  chatForm.addEventListener("submit", (e) => {
    e.preventDefault();
    sendQuestion(chatInput.value);
  });

  document.querySelectorAll(".starter-card").forEach((card) => {
    card.addEventListener("click", () => {
      const q = card.getAttribute("data-question");
      if (q) sendQuestion(q);
    });
  });

  clearChatBtn.addEventListener("click", async () => {
    await fetch(`/api/memory?session_id=${encodeURIComponent(sessionId)}`, { method: "DELETE" }).catch(() => {});
    await createNewSession();
    showToast("Chat cleared");
  });

  if (exportChatBtn) {
    exportChatBtn.addEventListener("click", () => {
      if (!chatHistory.length) {
        showToast("No chat messages to export yet");
        return;
      }
      const lines = ["# Jamia Hamdard AI Assistant Chat Transcript", ""];
      chatHistory.forEach((m) => {
        const speaker = m.role === "user" ? "Student" : `Jamia Hamdard Assistant (${m.category || "Info"})`;
        lines.push(`**${speaker}** [${m.time || ""}]: ${m.text}`, "");
      });
      const blob = new Blob([lines.join("\n")], { type: "text/markdown;charset=utf-8" });
      const url = URL.createObjectURL(blob);
      const a = document.createElement("a");
      a.href = url;
      a.download = "jamia-hamdard-chat.md";
      a.click();
      URL.revokeObjectURL(url);
      showToast("Chat transcript exported");
    });
  }

  enquiryForm.addEventListener("submit", async (e) => {
    e.preventDefault();
    const payload = {
      name: document.getElementById("enqName").value.trim(),
      email: document.getElementById("enqEmail").value.trim(),
      topic: document.getElementById("enqTopic").value,
      question: enqQuestion.value.trim(),
    };
    if (!payload.question) return;

    try {
      const res = await fetch("/api/enquiry", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(payload),
      });
      const data = await res.json();
      if (!res.ok) throw new Error(data.error || "Failed to submit");
      enquiryForm.reset();
      closeModal("enquiryModal");
      showToast(data.message || "Enquiry submitted!");
    } catch (err) {
      showToast(err.message || "Could not submit enquiry");
    }
  });

  // ---------- Optional Voice Input ----------
  const SpeechRecognition = window.SpeechRecognition || window.webkitSpeechRecognition;
  if (SpeechRecognition) {
    voiceBtn.classList.remove("hidden");
    const recognition = new SpeechRecognition();
    recognition.lang = "en-IN";
    recognition.interimResults = false;

    voiceBtn.addEventListener("click", () => {
      voiceBtn.classList.add("listening");
      recognition.start();
    });

    recognition.onresult = (event) => {
      const transcript = event.results[0]?.[0]?.transcript || "";
      if (transcript) {
        chatInput.value = transcript;
        sendQuestion(transcript);
      }
    };

    recognition.onend = () => voiceBtn.classList.remove("listening");
    recognition.onerror = () => {
      voiceBtn.classList.remove("listening");
      showToast("Voice input could not capture audio");
    };
  }

  // ---------- Init ----------
  loadHistory();
  renderMessages();
  loadFaqs();
  switchSession(sessionId);
})();
