const WS_URL = `${location.protocol === "https:" ? "wss:" : "ws:"}//${location.host}/ws`;
let ws = null;
let currentAgentMsg = null;
let reconnectTimer = null;
let wakeTimer = null;

const conversation = document.getElementById("conversation");
const statusBadge  = document.getElementById("status-badge");
const partialText  = document.getElementById("partial-text");
const listenAnim   = document.getElementById("listening-anim");
const wakeAnim     = document.getElementById("wake-word-anim");
const connDot      = document.getElementById("connection-dot");
const connLabel    = document.getElementById("connection-label");
const clearButton  = document.getElementById("clear-btn");
const panelNav     = document.getElementById("panel-nav");
const menuToggle   = document.getElementById("menu-toggle");
const liveView     = document.getElementById("live-view");
const automationView = document.getElementById("automation-view");
const routes = {
  "/": liveView,
  "/automacoes": automationView,
  "/personalidade": document.getElementById("personality-view"),
  "/ias-e-modelos": document.getElementById("llm-profiles-view"),
  "/memoria": document.getElementById("action-memory-view"),
  "/lembretes": document.getElementById("reminders-view"),
  "/diagnostico": document.getElementById("diagnostic-view"),
  "/configuracoes": document.getElementById("settings-view"),
};

const STATE_LABELS = {
  idle:       { text: "Aguardando “Juvenal”", cls: "idle" },
  wake:       { text: "Wake word detectada", cls: "wake" },
  listening:  { text: "Ouvindo…", cls: "listening" },
  processing: { text: "Processando…", cls: "processing" },
  speaking:   { text: "Respondendo…", cls: "speaking" },
};

function setUIState(state) {
  clearTimeout(wakeTimer);
  const s = STATE_LABELS[state] || STATE_LABELS.idle;
  statusBadge.textContent = s.text;
  statusBadge.className = `badge ${s.cls}`;

  wakeAnim.classList.toggle("hidden", state !== "wake");
  listenAnim.classList.toggle("hidden", state !== "listening");

  if (state !== "listening") partialText.textContent = "";
  if (state !== "listening") document.dispatchEvent(new Event("esp-input-stop"));
}

function addMessage(role, text) {
  const empty = conversation.querySelector(".empty-state");
  if (empty) empty.remove();

  const div = document.createElement("div");
  div.className = `message ${role}`;
  div.textContent = text;
  conversation.appendChild(div);
  while (conversation.children.length > 100) conversation.firstElementChild.remove();
  conversation.scrollTop = conversation.scrollHeight;
  return div;
}

function connect() {
  ws = new WebSocket(WS_URL);

  ws.onopen = () => {
    connDot.className = "dot connected";
    connLabel.textContent = "Servidor conectado";
    clearButton.disabled = false;
    clearTimeout(reconnectTimer);
  };

  ws.onclose = () => {
    connDot.className = "dot disconnected";
    connLabel.textContent = "Reconectando…";
    clearButton.disabled = true;
    document.dispatchEvent(new Event("esp-input-stop"));
    reconnectTimer = setTimeout(connect, 3000);
  };

  ws.onerror = (e) => console.error("WebSocket erro:", e);

  ws.onmessage = ({ data }) => {
    const msg = JSON.parse(data);
    handleEvent(msg);
  };
}

function handleEvent(msg) {
  switch (msg.event) {
    case "connected":
      setUIState(msg.state || "idle");
      break;

    case "wake_word":
      setUIState("wake");
      wakeTimer = setTimeout(() => setUIState("listening"), 800);
      break;

    case "state_change":
      setUIState(msg.state);
      break;

    case "esp_input_level":
      if (!liveView.hidden && statusBadge.classList.contains("listening")) {
        document.dispatchEvent(new CustomEvent("esp-input-level", { detail: msg }));
      }
      break;

    case "transcript_partial":
      partialText.textContent = `"${msg.text}"`;
      break;

    case "transcript_final":
      partialText.textContent = "";
      break;

    case "user_message":
      addMessage("user", msg.text);
      break;

    case "assistant_start":
      currentAgentMsg = addMessage("agent", "");
      currentAgentMsg.classList.add("streaming");
      break;

    case "assistant_token":
      if (currentAgentMsg) {
        currentAgentMsg.textContent += msg.token;
        conversation.scrollTop = conversation.scrollHeight;
      }
      break;

    case "assistant_end":
      if (currentAgentMsg) {
        currentAgentMsg.classList.remove("streaming");
        if (msg.status === "failed") currentAgentMsg.textContent += " [Resposta incompleta]";
        currentAgentMsg = null;
      }
      break;

    case "busy":
      addMessage("system", "Juvenal está ocupado. Aguarde a interação atual terminar.");
      break;

    case "error":
      addMessage("system", `Não foi possível concluir a operação: ${msg.code || "erro"}.`);
      break;

    case "delivery_result":
      if (msg.status === "failed") {
        addMessage("system", `Falha na entrega (${msg.error}). Nenhum reenvio automático foi feito.`);
      }
      break;

    case "information_sources": {
      const data = msg.data || {};
      const sources = data.sources || (data.url ? [{url: data.url, title: data.source}] : []);
      const box = addMessage("system", `Fontes consultadas${data.cached ? " (cache)" : ""}: `);
      for (const source of sources.slice(0, 3)) {
        try {
          const url = new URL(source.url);
          if (!["http:", "https:"].includes(url.protocol)) continue;
          const link = document.createElement("a");
          link.href = url.href; link.target = "_blank"; link.rel = "noopener noreferrer";
          link.textContent = (source.title || url.hostname) + " ";
          box.appendChild(link);
        } catch (_) { /* Referência inválida não interrompe o painel. */ }
      }
      break;
    }

    case "tool_result":
      if (msg.name === "home_assistant" && msg.code === "hass_action_done" && msg.status === "success") {
        addMessage("system", "Home Assistant confirmou a ação.");
      } else if (msg.name === "home_assistant" && msg.code === "hass_text_accepted") {
        addMessage("system", "Pedido recebido pelo serviço externo. Execução ainda sem confirmação.");
      } else if (msg.status === "unknown") {
        addMessage("system", "O resultado da automação é incerto. Nenhum reenvio automático será feito.");
      } else if (msg.name === "home_assistant" && msg.status === "failed") {
        addMessage("system", "O Home Assistant informou uma falha na operação.");
      }
      break;

    case "history_cleared":
      currentAgentMsg = null;
      conversation.innerHTML = `
        <div class="empty-state">
          <p>Diga <strong>“Juvenal”</strong> para começar.</p>
          <small>Histórico limpo</small>
        </div>`;
      break;
  }
}

function clearHistory() {
  if (ws && ws.readyState === WebSocket.OPEN) {
    ws.send(JSON.stringify({ action: "clear_history" }));
  }
}

function setMenu(open) {
  menuToggle.setAttribute("aria-expanded", String(open));
  panelNav.classList.toggle("open", open);
}

function updateRoute(moveFocus = false) {
  const path = location.pathname.replace(/\/$/, "") || "/";
  const view = routes[path] || liveView;
  for (const page of Object.values(routes)) page.hidden = page !== view;
  const title = view.querySelector("h1");
  document.title = `${title.textContent} · Juvenal`;
  for (const link of panelNav.querySelectorAll("a")) {
    if (routes[link.pathname] === view) link.setAttribute("aria-current", "page");
    else link.removeAttribute("aria-current");
  }
  setMenu(false);
  if (moveFocus) {
    document.querySelector("main").scrollTop = 0;
    title.focus({ preventScroll: true });
  }
  if (view === liveView) conversation.scrollTop = conversation.scrollHeight;
  document.dispatchEvent(new Event("panel:route"));
}

menuToggle.addEventListener("click", () => setMenu(!panelNav.classList.contains("open")));
document.addEventListener("keydown", (event) => {
  if (event.key === "Escape" && panelNav.classList.contains("open")) {
    setMenu(false);
    menuToggle.focus();
  }
});
for (const link of document.querySelectorAll("a[data-route]")) {
  link.addEventListener("click", (event) => {
    if (event.button !== 0 || event.ctrlKey || event.metaKey || event.shiftKey || event.altKey) return;
    event.preventDefault();
    if (link.pathname !== location.pathname) history.pushState(null, "", link.pathname);
    updateRoute(true);
  });
}
window.addEventListener("popstate", () => updateRoute(true));
clearButton.addEventListener("click", clearHistory);
updateRoute();
connect();
