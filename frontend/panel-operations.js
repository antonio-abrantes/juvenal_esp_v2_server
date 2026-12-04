(() => {
  const byId = (id) => document.getElementById(id);
  const diagnosticView = byId("diagnostic-view");
  const settingsView = byId("settings-view");
  const logFeedback = byId("diagnostic-feedback");
  const logList = byId("diagnostic-logs");
  const filterForm = byId("diagnostic-filters");
  const prev = byId("diagnostic-prev");
  const next = byId("diagnostic-next");
  const pageNumber = byId("diagnostic-page");
  const retentionForm = byId("diagnostic-retention");
  const retentionFields = byId("retention-fields");
  const retentionInput = byId("retention-days");
  const retentionRestore = byId("retention-restore");
  const retentionFeedback = byId("retention-feedback");
  const settingsList = byId("effective-settings");
  const settingsFeedback = byId("effective-settings-feedback");
  const diagnosticURL = "/api/panel/diagnostics";
  const retentionURL = diagnosticURL + "/retention";
  const levels = { INFO: "Informação", WARNING: "Aviso", ERROR: "Erro" };
  const sources = {
    servidor: "Servidor", conversa: "Conversa", audio: "Áudio", esp: "ESP32",
    eventos: "Eventos", home_assistant: "Home Assistant",
  };
  const values = {
    llm: "Modelo de conversa (LLM)", asr: "Reconhecimento de voz (STT)",
    tts: "Síntese de voz (TTS)", output: "Modo de saída", home_assistant: "Home Assistant",
    events: "Recepção de eventos", event_actions: "Ações por evento", event_delivery: "Avisos no ESP32",
    esp_control: "Controle em espera do ESP32", esp_voice: "Sessão de voz do ESP32",
  };
  const statuses = {
    ready: "Disponível", unavailable: "Indisponível", disabled: "Desativado",
    configured: "Configurado", online: "Conectado", unobserved: "Sem conexão observada",
  };
  const reasons = {
    events_disabled: "Recepção de eventos desativada.",
    events_api_key_missing: "Chave de eventos ausente.",
    events_starting: "Fila iniciando.",
    event_actions_disabled: "Ações por evento desativadas.",
    notification_device_offline_or_incompatible: "ESP32 sem conexão compatível para avisos.",
    notification_device_token_missing: "Credencial do ESP32 ausente.",
    notification_speaker_unavailable: "Alto-falante indisponível no ESP32.",
    notification_tts_unavailable: "Síntese de voz para avisos indisponível.",
    hass_disabled: "Integração com Home Assistant desativada.",
    catalog_invalid: "Catálogo de automações inválido.",
    catalog_has_no_enabled_actions: "Catálogo sem ações habilitadas.",
  };
  const errors = {
    panel_credentials_required: "Configure o usuário e a senha do painel no servidor.",
    panel_unauthorized: "Entre com as credenciais do painel do servidor.",
    panel_origin_rejected: "Abra o painel pelo endereço do próprio servidor para salvar.",
    diagnostic_filter_invalid: "Confira os filtros de diagnóstico.",
    diagnostic_retention_invalid: "Informe um número inteiro dentro do intervalo de retenção.",
    diagnostic_storage_unavailable: "Armazenamento de diagnóstico indisponível.",
  };
  const clock = new Intl.DateTimeFormat("pt-BR", { dateStyle: "short", timeStyle: "medium" });
  const number = new Intl.NumberFormat("pt-BR");
  const mib = new Intl.NumberFormat("pt-BR", { maximumFractionDigits: 2 });
  let filters = new URLSearchParams(new FormData(filterForm));
  let cursors = [""];
  let page = 0;
  let nextCursor = null;
  let logRequest;
  let settingsRequest;
  let retentionRequest;
  let retention;
  let retentionDirty = false;
  let saving = false;
  let timer;

  function node(tag, text, className) {
    const element = document.createElement(tag);
    element.textContent = text;
    if (className) element.className = className;
    return element;
  }

  function feedback(element, text = "", error = false) {
    if (element.textContent !== text) element.textContent = text;
    element.classList.toggle("error", error);
  }

  async function request(path, options) {
    const response = await fetch(path, { credentials: "same-origin", cache: "no-store", ...options });
    const data = await response.json();
    if (!response.ok) throw new Error(errors[data.error] || "Não foi possível concluir a operação.");
    return data;
  }

  function logRow(item) {
    const row = document.createElement("li");
    const time = node("time", clock.format(item.stamp), "muted");
    time.dateTime = new Date(item.stamp).toISOString();
    row.append(time,
      node("span", levels[item.level] || item.level, `level-${item.level.toLowerCase()}`),
      node("span", sources[item.source] || item.source, "muted diagnostic-source"),
      node("span", item.message, "diagnostic-message"));
    return row;
  }

  async function loadLogs(index = page, cursor = cursors[page]) {
    logRequest?.abort();
    const controller = new AbortController();
    logRequest = controller;
    const query = new URLSearchParams(filters);
    if (cursor) query.set("before", cursor);
    prev.disabled = next.disabled = true;
    try {
      const data = await request(`${diagnosticURL}?${query}`, { signal: controller.signal });
      if (logRequest !== controller) return;
      logList.replaceChildren(...data.entries.map(logRow));
      page = index;
      cursors[page] = cursor;
      cursors.length = page + 1;
      nextCursor = data.next_cursor;
      pageNumber.textContent = `Página ${page + 1}`;
      const notice = data.entries.length ? "" : "Nenhum registro para estes filtros.";
      const dropped = data.retention.dropped;
      feedback(logFeedback, [notice, dropped > 0 ? "Alguns registros foram descartados nesta execução." : ""]
        .filter(Boolean).join(" "));
    } catch (error) {
      if (error.name !== "AbortError") feedback(logFeedback, error.message, true);
    } finally {
      if (logRequest === controller) {
        logRequest = null;
        prev.disabled = page === 0;
        next.disabled = !nextCursor;
      }
    }
  }

  function settingItem(item) {
    const entry = document.createElement("div");
    entry.append(node("dt", values[item.key] || item.key));
    if (item.value) entry.append(node("dd", item.value));
    entry.append(node("dd", statuses[item.status] || item.status, `effective-status ${item.status}`),
      node("dd", { device: "Origem no dispositivo", panel: "Perfil salvo no painel" }[item.source]
        || "Base do servidor", "muted"));
    if (item.reason && item.status === "unavailable") {
      entry.append(node("dd", reasons[item.reason] || item.reason, "muted"));
    }
    return entry;
  }

  async function loadSettings() {
    const controller = new AbortController();
    settingsRequest = controller;
    try {
      const data = await request("/api/panel/settings", { signal: controller.signal });
      if (settingsRequest !== controller) return;
      settingsList.replaceChildren(...data.items.map(settingItem));
      feedback(settingsFeedback);
    } catch (error) {
      if (error.name !== "AbortError") feedback(settingsFeedback, error.message, true);
    } finally {
      if (settingsRequest === controller) settingsRequest = null;
    }
  }

  function showRetention(data) {
    retention = data;
    if (!retentionDirty) retentionInput.value = data.days;
    retentionInput.max = data.max_days;
    retentionRestore.disabled = data.source !== "panel" && !retentionDirty;
    byId("retention-source").textContent = data.source === "panel"
      ? `Salvo pelo painel. Padrão do servidor de ${data.base_days} dias.`
      : `Padrão do servidor de ${data.base_days} dias.`;
    const used = mib.format(data.used_bytes / 1048576);
    const limit = mib.format(data.limit_bytes / 1048576);
    byId("diagnostic-storage").textContent =
      `${used} MiB usados. Limites de ${limit} MiB de armazenamento e ${number.format(data.max_records)} registros.`;
    retentionFields.disabled = saving;
  }

  async function loadRetention() {
    const controller = new AbortController();
    retentionRequest = controller;
    try {
      const data = await request(retentionURL, { signal: controller.signal });
      if (retentionRequest !== controller) return;
      if (!retention) feedback(retentionFeedback);
      showRetention(data);
    } catch (error) {
      if (error.name !== "AbortError" && !retention) feedback(retentionFeedback, error.message, true);
    } finally {
      if (retentionRequest === controller) retentionRequest = null;
    }
  }

  async function writeRetention(restore = false) {
    if (!retention || saving) return;
    const days = restore ? retention.base_days : retentionInput.valueAsNumber;
    const purge = days < retention.days;
    const discard = "Registros de diagnóstico anteriores ao novo prazo serão removidos.";
    if (restore || purge) {
      const message = restore ? `Restaurar a retenção padrão do servidor de ${days} dias?` : "Reduzir a retenção?";
      if (!window.confirm([message, purge ? discard : ""].filter(Boolean).join(" "))) return;
    }
    saving = true;
    retentionRequest?.abort();
    retentionRequest = null;
    retentionFields.disabled = true;
    feedback(retentionFeedback, "Salvando…");
    try {
      const path = restore ? retentionURL : `${retentionURL}?days=${days}`;
      const data = await request(path, {
        method: restore ? "DELETE" : "PUT", headers: { "X-Juvenal-Diagnostics": "1" },
      });
      retentionDirty = false;
      showRetention(data);
      feedback(retentionFeedback, restore ? "Retenção padrão restaurada." : "Retenção salva.");
    } catch (error) {
      feedback(retentionFeedback, error.message, true);
    } finally {
      saving = false;
      retentionFields.disabled = false;
    }
  }

  function refresh() {
    if (!diagnosticView.hidden && !document.hidden && !logRequest) loadLogs();
    if (settingsView.hidden || document.hidden) return;
    if (!settingsRequest) loadSettings();
    if (!retentionRequest && !saving) loadRetention();
  }

  function visit() {
    clearInterval(timer);
    if (diagnosticView.hidden || document.hidden) logRequest?.abort();
    if (settingsView.hidden || document.hidden) {
      settingsRequest?.abort();
      retentionRequest?.abort();
    }
    if (document.hidden || diagnosticView.hidden && settingsView.hidden) return;
    refresh();
    timer = setInterval(refresh, 5000);
  }

  filterForm.addEventListener("submit", (event) => {
    event.preventDefault();
    filters = new URLSearchParams(new FormData(filterForm));
    page = 0;
    cursors = [""];
    nextCursor = null;
    logList.replaceChildren();
    pageNumber.textContent = "Página 1";
    feedback(logFeedback, "Consultando registros…");
    loadLogs();
  });
  prev.addEventListener("click", () => loadLogs(page - 1, cursors[page - 1]));
  next.addEventListener("click", () => loadLogs(page + 1, nextCursor));
  retentionInput.addEventListener("input", () => {
    retentionDirty = true;
    retentionRestore.disabled = false;
  });
  retentionForm.addEventListener("submit", (event) => {
    event.preventDefault();
    writeRetention();
  });
  retentionRestore.addEventListener("click", () => writeRetention(true));
  document.addEventListener("panel:route", visit);
  document.addEventListener("visibilitychange", visit);
  visit();
})();
