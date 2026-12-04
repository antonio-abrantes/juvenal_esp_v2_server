(() => {
  const byId = (id) => document.getElementById(id);
  const view = byId("automation-view");
  const tags = byId("expression-tags");
  const select = byId("speech-expression");
  const speechText = byId("speech-text");
  const reactionButton = byId("send-reaction");
  const speechButton = byId("send-speech");
  const feedback = byId("event-feedback");
  const receipt = byId("event-receipt");
  const connection = byId("event-availability");
  const trackedJobKey = "juvenal-panel-job";
  const terminal = new Set(["played", "completed", "failed", "unknown", "expired"]);
  const labels = {
    neutral: "Neutro", listening: "Ouvindo", thinking: "Pensando", happy: "Feliz",
    sad: "Triste", angry: "Bravo", surprised: "Surpreso", talking: "Falando",
    sleepy: "Sonolento", confused: "Confuso", worried: "Preocupado", wink: "Piscando",
    love: "Apaixonado", playful: "Brincalhão", silly: "Bobo", smirk: "Sorriso de canto",
    working_hard: "Concentrado", excited: "Animado", cool: "Estiloso", cry: "Chorando",
    celebrate: "Comemorando", look_around: "Olhando ao redor", eye_twitch: "Transtornado",
    troll_grin: "Sorriso travesso", side_eye: "Olhar de lado", scheming: "Maquinando",
    wild_laugh: "Gargalhada", dazed: "Atônito", delighted: "Encantado",
    skeptical: "Cético", tearful_smile: "Sorriso choroso", resigned: "Resignado",
  };
  const messages = {
    panel_credentials_required: "Configure PANEL_USERNAME e PANEL_PASSWORD no servidor para usar os controles.",
    panel_unauthorized: "Entre com as credenciais do painel do servidor.",
    panel_origin_rejected: "Abra o painel pelo endereço do servidor para enviar.",
    events_disabled: "Eventos do servidor estão desativados.",
    events_api_key_missing: "A configuração dos eventos do servidor está incompleta.",
    events_starting: "A fila de eventos está iniciando.",
    events_storage_unavailable: "A fila de eventos está indisponível.",
    events_rate_limited: "Muitos envios em sequência. Aguarde um pouco e tente novamente.",
    events_busy: "O servidor está ocupado. Aguarde um pouco e tente novamente.",
    queue_full: "A fila de eventos está cheia. Tente novamente quando houver espaço.",
    notification_device_token_missing: "Falta configurar a conexão com o ESP32.",
    notification_device_offline_or_incompatible: "Aguardando a conexão de eventos do ESP32.",
    notification_speaker_unavailable: "O alto-falante do ESP32 está indisponível.",
    notification_tts_unavailable: "A síntese de voz está indisponível.",
    notification_requires_piper: "O envio de fala ao ESP32 requer Piper.",
    unsupported_expression: "O ESP32 não oferece a expressão selecionada.",
    event_text_invalid: "O texto da fala é inválido ou excede o limite.",
    event_text_required: "Escreva o texto que o Juvenal deve falar.",
    event_not_found: "O envio saiu do histórico de eventos.",
    reaction_failed: "O ESP32 não conseguiu mostrar a expressão.",
    event_expired: "O prazo para a entrega terminou.",
  };
  const deliveryLabels = {
    not_started: "Aguardando o dispositivo",
    control_confirmed: "ESP32 reservou a entrega",
    delivering: "Em entrega",
    played: "Fala reproduzida no ESP32",
    completed: "Expressão exibida pelo ESP32",
    failed: "Falha na entrega",
    unknown: "Resultado incerto",
    expired: "Prazo de entrega expirado",
  };
  let availability = null;
  let selected = "neutral";
  let expressionKey = "";
  let latestJob = null;
  let pendingRequest = null;
  let sending = false;
  let refreshing = false;
  let timer = null;

  function showFeedback(text, error = false) {
    feedback.textContent = text;
    feedback.hidden = !text;
    feedback.classList.toggle("error", error);
  }

  function rememberJob(jobId) {
    try {
      if (jobId) sessionStorage.setItem(trackedJobKey, jobId);
      else sessionStorage.removeItem(trackedJobKey);
    } catch {
      // Acompanhar o envio na aba atual mesmo quando o armazenamento é bloqueado.
    }
  }

  async function request(path = "", payload) {
    const controller = new AbortController();
    const options = { credentials: "same-origin", cache: "no-store", signal: controller.signal };
    if (payload) {
      options.method = "POST";
      options.headers = { "Content-Type": "application/json", "X-Juvenal-Events-Panel": "1" };
      options.body = JSON.stringify(payload);
    }
    const timeout = setTimeout(() => controller.abort(), 10000);
    try {
      const result = await fetch("/api/panel/events" + path, options);
      const data = await result.json();
      if (!result.ok) {
        const error = new Error(messages[data.error] || "O servidor não conseguiu concluir esta operação.");
        error.status = result.status;
        throw error;
      }
      return data;
    } finally {
      clearTimeout(timeout);
    }
  }

  function renderControls() {
    const available = Boolean(availability?.available);
    reactionButton.disabled = sending || !available;
    speechButton.disabled = sending || !available || !availability.speech_available
      || availability.delivery_reason === "notification_speaker_unavailable";
    if (!available) {
      connection.textContent = availability ? messages[availability.reason] || "Eventos indisponíveis."
        : "Consultando o ESP32…";
    } else if (availability.busy) {
      connection.textContent = "Juvenal ocupado · novos envios ficam na fila";
    } else {
      connection.textContent = availability.online ? "ESP32 conectado"
        : "ESP32 desconectado do canal de eventos · novos envios ficam na fila";
    }
    byId("speech-availability").textContent = available &&
      (!availability.speech_available || availability.delivery_reason === "notification_speaker_unavailable")
      ? messages[availability.delivery_reason] || "A fala está indisponível." : "";
  }

  function applyAvailability(data) {
    availability = data;
    const supported = data.online ? data.device_expressions : data.expressions;
    const key = supported.join(",");
    if (key !== expressionKey) {
      expressionKey = key;
      const previousSpeech = select.value;
      if (!supported.includes(selected)) selected = "neutral";
      tags.replaceChildren();
      select.replaceChildren();
      const expressions = ["neutral", ...supported.filter((value) => value !== "neutral")];
      for (const value of expressions) {
        const label = labels[value] || value;
        const button = document.createElement("button");
        button.type = "button";
        button.className = "tag";
        button.textContent = label;
        button.setAttribute("aria-pressed", String(value === selected));
        button.addEventListener("click", () => {
          selected = value;
          tags.querySelector('[aria-pressed="true"]')?.setAttribute("aria-pressed", "false");
          button.setAttribute("aria-pressed", "true");
        });
        tags.append(button);
        select.add(new Option(label, value));
      }
      select.value = expressions.includes(previousSpeech) ? previousSpeech : "neutral";
    }
    speechText.maxLength = data.text_limit;
    renderControls();
  }

  function renderReceipt(job) {
    receipt.hidden = false;
    byId("event-queue").textContent = job.status === "queued" ? "Na fila" : "Aceito pelo servidor";
    byId("event-action").textContent = job.action_status === "not_requested" ? "Sem ação do Home Assistant" : job.action_status;
    const delivery = (terminal.has(job.status) && deliveryLabels[job.status])
      || deliveryLabels[job.delivery_status] || "Aguardando confirmação da fila";
    byId("event-delivery").textContent = delivery
      + (job.error ? " · " + (messages[job.error] || job.error) : "");
  }

  function schedule(delay = 0) {
    clearTimeout(timer);
    if (!view.hidden && !document.hidden) timer = setTimeout(refresh, delay);
  }

  async function refresh() {
    if (view.hidden || document.hidden || refreshing) return;
    refreshing = true;
    const tracked = latestJob;
    try {
      if (tracked && !terminal.has(tracked.status)) {
        const result = await request("/" + tracked.job_id);
        if (latestJob === tracked) {
          latestJob = result.job;
          renderReceipt(latestJob);
        }
        applyAvailability(result.availability);
      } else {
        applyAvailability(await request());
      }
    } catch (error) {
      availability = null;
      renderControls();
      connection.textContent = error.status ? error.message : "Sem resposta do servidor.";
      if (error.status === 404 && latestJob === tracked) {
        latestJob = null;
        rememberJob(null);
        byId("event-delivery").textContent = error.message;
      }
    } finally {
      refreshing = false;
      schedule(latestJob && !terminal.has(latestJob.status) ? 2200 : 6000);
    }
  }

  async function send(kind, expression, text) {
    if (!availability?.available || sending) return;
    if (kind === "notification" && new TextEncoder().encode(text).length > availability.text_limit) {
      showFeedback(messages.event_text_invalid, true);
      return;
    }
    const fields = { schema_version: 1, kind, expression };
    if (kind === "notification") fields.text = text;
    const signature = JSON.stringify(fields);
    if (pendingRequest?.signature !== signature) {
      const bytes = crypto.getRandomValues(new Uint8Array(16));
      const eventId = Array.from(bytes, (byte) => byte.toString(16).padStart(2, "0")).join("");
      pendingRequest = { signature, payload: { ...fields, event_id: eventId } };
    }
    sending = true;
    renderControls();
    showFeedback("Enviando…");
    try {
      latestJob = { ...await request("", pendingRequest.payload), action_status: "not_requested" };
      pendingRequest = null;
      renderReceipt(latestJob);
      showFeedback("Aceito pelo servidor. A entrega é confirmada separadamente.");
      rememberJob(latestJob.job_id);
    } catch (error) {
      showFeedback(error.status ? error.message
        : "Envio sem confirmação. Tente novamente com os mesmos dados para consultar ou enfileirar esse pedido.", true);
    } finally {
      sending = false;
      renderControls();
      schedule();
    }
  }

  reactionButton.addEventListener("click", () => send("reaction", selected));
  byId("speech-form").addEventListener("submit", (event) => {
    event.preventDefault();
    const text = speechText.value.trim();
    if (text) send("notification", select.value, text);
    else showFeedback(messages.event_text_required, true);
  });
  try {
    const lastId = sessionStorage.getItem(trackedJobKey);
    if (/^[0-9a-f]{32}$/.test(lastId || "")) latestJob = { job_id: lastId };
  } catch {
    // Alguns navegadores bloqueiam o armazenamento da aba.
  }
  document.addEventListener("panel:route", () => schedule());
  document.addEventListener("visibilitychange", () => schedule());
  schedule();
})();
