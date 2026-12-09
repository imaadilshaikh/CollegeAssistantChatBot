/**
 * static/js/api.js - Reusable REST API client with consistent error handling.
 */
(() => {
  async function requestJson(url, options = {}) {
    const res = await fetch(url, options);
    let data = {};
    try {
      data = await res.json();
    } catch {
      data = {};
    }
    if (!res.ok) {
      throw new Error(data.error || `Request failed (${res.status})`);
    }
    return data;
  }

  window.JHApi = {
    requestJson,
    getSessions: () => requestJson("/api/sessions"),
    createSession: (title = "New Chat") =>
      requestJson("/api/sessions", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ title }),
      }),
    getMemory: (sessionId) => requestJson(`/api/memory?session_id=${encodeURIComponent(sessionId)}`),
    deleteMemory: (sessionId) =>
      requestJson(`/api/memory?session_id=${encodeURIComponent(sessionId)}`, { method: "DELETE" }),
    getFaqs: (queryString = "") => requestJson(`/api/faqs${queryString ? "?" + queryString : ""}`),
    sendChat: (payload) =>
      requestJson("/api/chat", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(payload),
      }),
    checkEligibility: (percentage, stream) =>
      requestJson("/api/eligibility", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ percentage, stream }),
      }),
    submitFeedback: (payload) =>
      requestJson("/api/feedback", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(payload),
      }),
    submitEnquiry: (payload) =>
      requestJson("/api/enquiry", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(payload),
      }),
  };
})();
