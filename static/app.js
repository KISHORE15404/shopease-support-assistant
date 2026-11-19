"use strict";

(() => {
  const STORAGE_KEY = "shopease.session.v1";
  const byId = (id) => document.getElementById(id);
  const form = byId("chat-form");
  const input = byId("chat-input");
  const send = byId("send-btn");
  const list = byId("message-list");
  const empty = byId("empty-state");
  const loading = byId("loading-indicator");
  const errorBanner = byId("error-banner");
  const retry = byId("retry-btn");
  const counter = byId("char-counter");
  const status = byId("chat-status");
  const conversation = document.querySelector(".conversation");
  let sessionId = null;
  let busy = false;
  let historyBlocked = false;
  let generation = 0;
  let activeController = null;
  let uiOptions = { renderMarkup: false, forgetHistory: false, unlimitedInput: false };
  const votes = new Map();

  function node(tag, testId, text, className) {
    const element = document.createElement(tag);
    element.dataset.testid = testId;
    if (text !== undefined) element.textContent = text;
    if (testId === "message-content" && uiOptions.renderMarkup) element.innerHTML = text;
    if (className) element.className = className;
    return element;
  }

  function storageNotice() {
    const notice = byId("storage-notice");
    notice.textContent = "Browser storage is unavailable. This chat will work, but its session cannot be restored after refresh.";
    notice.hidden = false;
  }

  function rememberSession(value) {
    sessionId = value;
    try {
      if (value) localStorage.setItem(STORAGE_KEY, value);
      else localStorage.removeItem(STORAGE_KEY);
    } catch {
      storageNotice();
    }
  }

  function readSession() {
    try {
      return localStorage.getItem(STORAGE_KEY);
    } catch {
      storageNotice();
      return null;
    }
  }

  function clearError() {
    errorBanner.hidden = true;
    byId("error-message").textContent = "";
    retry.hidden = true;
  }

  function showError(message, canRetryHistory = false) {
    byId("error-message").textContent = message;
    errorBanner.hidden = false;
    retry.hidden = !canRetryHistory;
  }

  function updateControls() {
    const length = input.value.length;
    counter.textContent = uiOptions.unlimitedInput ? `${length} characters` : `${length} / 1000`;
    counter.classList.toggle("at-limit", !uiOptions.unlimitedInput && length >= 1000);
    input.setAttribute("aria-invalid", String(!uiOptions.unlimitedInput && length > 1000));
    input.disabled = busy;
    send.disabled = busy || historyBlocked || !input.value.trim() || (!uiOptions.unlimitedInput && length > 1000);
    retry.disabled = busy;
    loading.hidden = !busy;
    list.setAttribute("aria-busy", String(busy));
  }

  function setBusy(value, text = "Finding the right policy…") {
    busy = value;
    byId("loading-text").textContent = text;
    updateControls();
    scrollToLatest();
  }

  function scrollToLatest() {
    conversation.scrollTop = conversation.scrollHeight;
  }

  async function api(path, options = {}) {
    const controller = options.controller || new AbortController();
    let timedOut = false;
    const timeout = window.setTimeout(() => {
      timedOut = true;
      controller.abort();
    }, 150000);
    try {
      const response = await fetch(path, {
        method: options.method || "GET",
        headers: options.body ? { "Content-Type": "application/json" } : {},
        body: options.body ? JSON.stringify(options.body) : undefined,
        signal: controller.signal,
        cache: "no-store",
        credentials: "same-origin",
      });
      const payload = await response.json().catch(() => null);
      if (!response.ok) {
        const fallback = `Request failed (${response.status}).`;
        let message = payload?.error?.message || fallback;
        const wait = response.headers.get("Retry-After");
        if (response.status === 429 && wait) message += ` Try again in ${wait} seconds.`;
        const requestId = response.headers.get("X-Request-ID");
        if (requestId) message += ` Request ID: ${requestId}`;
        const error = new Error(message);
        error.status = response.status;
        throw error;
      }
      if (!payload) throw new Error("The server returned an unreadable response.");
      return payload;
    } catch (error) {
      if (timedOut) throw new Error("The request timed out. It may have reached the server. Refresh to check history before sending again.");
      if (error.name === "AbortError") throw error;
      if (error instanceof TypeError) throw new Error("Cannot reach ShopEase. Check your connection and try again. If a send was interrupted, refresh to check history first.");
      throw error;
    } finally {
      window.clearTimeout(timeout);
    }
  }

  function renderSources(sources, article) {
    if (!sources?.length) return;
    const container = node("div", "sources", undefined, "sources");
    for (const source of sources) {
      const details = node("details", "source-citation", undefined, "source");
      const summary = node("summary", "source-link", `Source: ${source.doc}`);
      const body = node("dl", "source-details", undefined, "source-body");
      for (const [label, value, testId] of [
        ["Document", source.doc, "source-doc"],
        ["Chunk", source.chunk_id, "source-chunk"],
        ["Similarity (not confidence)", Number(source.score).toFixed(3), "source-score"],
      ]) {
        body.append(node("dt", `${testId}-label`, label), node("dd", testId, value));
      }
      details.append(summary, body);
      container.append(details);
    }
    article.append(container);
  }

  function renderFeedback(messageId, article) {
    if (!messageId) return;
    const row = node("div", "feedback-controls", undefined, "feedback");
    row.setAttribute("role", "group");
    row.setAttribute("aria-label", "Rate this answer");
    const feedbackStatus = node("span", "feedback-status", "", "feedback-status");
    feedbackStatus.setAttribute("role", "status");
    const buttons = [];
    const paintVote = () => {
      const vote = votes.get(messageId);
      for (const button of buttons) {
        button.disabled = Boolean(vote);
        button.setAttribute("aria-pressed", String(vote === button.dataset.rating));
      }
      if (vote) feedbackStatus.textContent = vote === "recorded" ? "Feedback already recorded." : "Thanks for your feedback.";
    };
    for (const [rating, symbol, label] of [
      ["up", "👍", "Helpful answer"],
      ["down", "👎", "Unhelpful answer"],
    ]) {
      const button = node("button", `feedback-${rating}`, symbol);
      button.type = "button";
      button.dataset.rating = rating;
      button.setAttribute("aria-label", label);
      button.setAttribute("aria-pressed", "false");
      buttons.push(button);
      button.addEventListener("click", async () => {
        const version = generation;
        for (const candidate of buttons) candidate.disabled = true;
        feedbackStatus.textContent = "Saving…";
        try {
          await api("/feedback", { method: "POST", body: { message_id: messageId, rating } });
          if (version !== generation) return;
          votes.set(messageId, rating);
          paintVote();
        } catch (error) {
          if (version !== generation) return;
          if (error.status === 409) {
            votes.set(messageId, "recorded");
            paintVote();
          } else {
            for (const candidate of buttons) candidate.disabled = false;
            feedbackStatus.textContent = "Not saved. You can try again.";
            showError(error.message);
          }
        }
      });
      row.append(button);
    }
    row.append(feedbackStatus);
    article.append(row);
    paintVote();
  }

  function renderMessage(role, text, details = {}) {
    const bot = role === "assistant";
    const article = node("article", bot ? "message-bot" : "message-user", undefined, `message ${bot ? "bot" : "user"}`);
    article.setAttribute("aria-label", bot ? "ShopEase assistant" : "You");
    if (details.message_id) article.dataset.messageId = details.message_id;
    article.append(
      node("p", "message-label", bot ? "ShopEase assistant" : "You", "message-label"),
      node("div", "message-content", text, "message-content"),
    );
    if (bot) {
      const meta = node("div", "answer-meta", undefined, "answer-meta");
      if (details.refused) meta.append(node("span", "refusal-label", "Outside support scope"));
      else if (!details.sources?.length) meta.append(node("span", "no-sources-label", "No policy citation available"));
      if (Number.isFinite(details.latency_ms)) {
        meta.append(node("span", "answer-latency", `${(details.latency_ms / 1000).toFixed(2)} s`));
      }
      article.append(meta);
      renderSources(details.sources, article);
      renderFeedback(details.message_id, article);
    }
    list.append(article);
    empty.hidden = true;
    scrollToLatest();
    return article;
  }

  async function restoreHistory() {
    if (!sessionId) return;
    const version = ++generation;
    activeController?.abort();
    activeController = new AbortController();
    historyBlocked = true;
    clearError();
    setBusy(true, "Restoring your conversation…");
    try {
      const data = await api(`/history/${encodeURIComponent(sessionId)}`, { controller: activeController });
      if (version !== generation) return;
      if (!Array.isArray(data.messages)) throw new Error("The server returned invalid conversation history.");
      list.replaceChildren();
      for (const message of data.messages) renderMessage(message.role, message.content, message);
      empty.hidden = data.messages.length > 0;
      historyBlocked = false;
      status.textContent = "Your conversation has been restored.";
    } catch (error) {
      if (version !== generation || error.name === "AbortError") return;
      if (error.status === 404 || error.status === 422) {
        rememberSession(null);
        historyBlocked = false;
        showError("The saved conversation is unavailable. You can start a new chat.");
      } else {
        showError(`${error.message} Retry history or choose New chat.`, true);
      }
    } finally {
      if (version === generation) {
        setBusy(false);
        activeController = null;
      }
    }
  }

  form.addEventListener("submit", async (event) => {
    event.preventDefault();
    updateControls();
    if (send.disabled) return;
    const text = input.value;
    const version = generation;
    clearError();
    const pending = renderMessage("user", text);
    activeController = new AbortController();
    setBusy(true);
    let sent = false;
    try {
      const body = { message: text };
      if (sessionId) body.session_id = sessionId;
      const answer = await api("/chat", { method: "POST", body, controller: activeController });
      if (version !== generation) return;
      if (!answer.session_id || typeof answer.answer !== "string" || !answer.message_id) {
        throw new Error("The server returned an invalid chat response. Refresh to check history before sending again.");
      }
      rememberSession(answer.session_id);
      renderMessage("assistant", answer.answer, answer);
      input.value = "";
      sent = true;
      status.textContent = "Answer received.";
    } catch (error) {
      if (version !== generation || error.name === "AbortError") return;
      pending.remove();
      empty.hidden = list.children.length > 0;
      if (error.status === 404 && sessionId) {
        historyBlocked = true;
        showError("This conversation no longer exists. Choose New chat to continue.");
      } else {
        showError(error.message);
      }
      status.textContent = "Message could not be confirmed. Your draft has been kept.";
    } finally {
      if (version === generation) {
        setBusy(false);
        activeController = null;
        input.focus();
        if (sent) scrollToLatest();
      }
    }
  });

  input.addEventListener("input", updateControls);
  input.addEventListener("keydown", (event) => {
    if (event.key === "Enter" && !event.shiftKey && !event.isComposing) {
      event.preventDefault();
      if (!send.disabled) form.requestSubmit();
    }
  });
  byId("new-chat-btn").addEventListener("click", () => {
    ++generation;
    activeController?.abort();
    activeController = null;
    rememberSession(null);
    historyBlocked = false;
    votes.clear();
    list.replaceChildren();
    empty.hidden = false;
    input.value = "";
    clearError();
    setBusy(false);
    status.textContent = "New chat started.";
    input.focus();
  });
  byId("dismiss-error-btn").addEventListener("click", clearError);
  retry.addEventListener("click", restoreHistory);

  async function initialize() {
    const version = generation;
    setBusy(true, "Opening support chat…");
    try {
      const options = await api("/ui-config");
      if (version !== generation) return;
      uiOptions = options;
      if (uiOptions.unlimitedInput) input.removeAttribute("maxlength");
      sessionId = uiOptions.forgetHistory ? null : readSession();
      setBusy(false);
      if (sessionId) await restoreHistory();
    } catch (error) {
      if (version !== generation) return;
      setBusy(false);
      historyBlocked = true;
      showError(`${error.message} Refresh to load chat settings.`);
      updateControls();
    }
  }
  initialize();
})();
