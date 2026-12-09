/**
 * static/js/state.js - Centralized frontend state store for Jamia Hamdard Chatbot.
 * Manages per-browser private clientId, theme, active session, and auto-attaches
 * X-Client-Id to all same-origin /api/ requests so each user's chats stay private.
 */
(() => {
  const SESSION_KEY = "jh_session_id";
  const THEME_KEY = "jh_theme";
  const CLIENT_KEY = "jh_client_id";

  function getOrCreateClientId() {
    let cid = localStorage.getItem(CLIENT_KEY) || "";
    if (!/^[A-Za-z0-9_-]{8,64}$/.test(cid)) {
      const rand =
        window.crypto && typeof window.crypto.randomUUID === "function"
          ? window.crypto.randomUUID().replace(/-/g, "")
          : `${Date.now().toString(36)}_${Math.random().toString(36).slice(2, 12)}`;
      cid = `u_${rand}`;
      localStorage.setItem(CLIENT_KEY, cid);
    }
    return cid;
  }

  const clientId = getOrCreateClientId();

  // Automatically attach X-Client-Id to all same-origin /api/ fetch calls
  const origFetch = window.fetch.bind(window);
  window.fetch = (input, init = {}) => {
    const url = typeof input === "string" ? input : (input && input.url) || "";
    if (url.startsWith("/api/")) {
      const headers = new Headers(init.headers || (typeof input !== "string" && input.headers) || {});
      if (!headers.has("X-Client-Id")) {
        headers.set("X-Client-Id", clientId);
      }
      return origFetch(input, { ...init, headers });
    }
    return origFetch(input, init);
  };

  const state = {
    clientId,
    sessionId: localStorage.getItem(SESSION_KEY) || "",
    messages: [],
    faqCache: [],
    isBusy: false,
    isRecording: false,
    theme: localStorage.getItem(THEME_KEY) || "light",
  };

  window.JHState = {
    get: () => state,
    setSessionId(id) {
      state.sessionId = id || "";
      if (state.sessionId) {
        localStorage.setItem(SESSION_KEY, state.sessionId);
      } else {
        localStorage.removeItem(SESSION_KEY);
      }
    },
    setTheme(theme) {
      state.theme = theme === "dark" ? "dark" : "light";
      localStorage.setItem(THEME_KEY, state.theme);
    },
  };
})();
