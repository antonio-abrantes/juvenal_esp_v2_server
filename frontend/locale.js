(() => {
  const byId = (id) => document.getElementById(id);
  const view = byId("settings-view");
  const form = byId("locale-form");
  const fields = byId("locale-fields");
  const restore = byId("locale-restore");
  const feedback = byId("locale-feedback");
  const clock = byId("locale-clock");
  const source = byId("locale-source");
  const inputs = {
    city: byId("locale-city"), region: byId("locale-region"),
    country: byId("locale-country"), timezone: byId("locale-timezone"),
  };
  const messages = {
    panel_credentials_required: "Configure o usuário e a senha do painel no servidor.",
    panel_unauthorized: "Entre com as credenciais do painel do servidor.",
    panel_origin_rejected: "Abra o painel pelo próprio endereço do servidor para alterar as preferências.",
    locale_fields_invalid: "Confira os campos de localização e fuso.",
    locale_place_invalid: "Confira o nome da cidade, do estado ou do país.",
    locale_city_required: "Informe a cidade para usar esse estado ou país.",
    locale_timezone_invalid: "Informe um fuso IANA válido, como America/Sao_Paulo.",
    locale_timezone_data_missing: "A base de fusos está indisponível. No Windows, instale o pacote tzdata na venv do servidor.",
    locale_storage_unavailable: "As preferências salvas estão indisponíveis no servidor.",
  };
  let ready = false;
  let pending = false;
  let dirty = false;
  let dateDisplay;
  let serverTime;
  let timer;

  function status(message, error = false) {
    feedback.textContent = message;
    feedback.classList.toggle("error", error);
  }

  function showTime() {
    if (dateDisplay && !view.hidden && !document.hidden) {
      clock.textContent = dateDisplay.format(serverTime.timestamp + performance.now() - serverTime.started);
    }
  }

  function apply(data, updateFields) {
    if (updateFields) {
      for (const [key, input] of Object.entries(inputs)) input.value = data[key];
    }
    const format = { dateStyle: "full", timeStyle: "medium" };
    let timestamp = Date.parse(data.time);
    try {
      if (!data.timezone) throw new RangeError();
      dateDisplay = new Intl.DateTimeFormat("pt-BR", { ...format, timeZone: data.timezone });
    } catch {
      // A data ISO já traz a hora local do servidor, inclusive sem fuso IANA configurado.
      timestamp = Date.parse(data.time.slice(0, 19) + "Z");
      dateDisplay = new Intl.DateTimeFormat("pt-BR", { ...format, timeZone: "UTC" });
    }
    serverTime = { timestamp, started: performance.now() };
    showTime();
    source.textContent = (data.source === "panel" ? "Salvo pelo painel" : "Padrão do servidor")
      + " · " + (data.timezone_label || "Fuso do sistema");
  }

  async function request(method = "GET", progress = "Consultando preferências…", success = "") {
    if (pending) return;
    pending = true;
    const options = { method, credentials: "same-origin", cache: "no-store" };
    const writing = method !== "GET";
    if (writing) {
      options.headers = { "X-Juvenal-Locale": "1" };
      fields.disabled = true;
    }
    if (method === "PUT") {
      options.headers["Content-Type"] = "application/json";
      options.body = JSON.stringify(Object.fromEntries(
        Object.entries(inputs).map(([key, input]) => [key, input.value.trim()])
      ));
    }
    status(progress);
    try {
      const result = await fetch("/api/panel/locale", options);
      const data = await result.json();
      if (!result.ok) throw new Error(messages[data.error] || "Não foi possível concluir a operação.");
      if (writing) dirty = false;
      apply(data, !dirty);
      ready = true;
      status(messages[data.warning] || success, Boolean(data.warning));
    } catch (error) {
      status(error.message, true);
    } finally {
      pending = false;
      fields.disabled = !ready;
    }
  }

  function visit() {
    clearInterval(timer);
    if (view.hidden || document.hidden) return;
    showTime();
    timer = setInterval(showTime, 1000);
    request();
  }

  form.addEventListener("input", () => { dirty = true; });
  form.addEventListener("submit", (event) => {
    event.preventDefault();
    request("PUT", "Salvando…", "Salvo para as próximas conversas.");
  });
  restore.addEventListener("click", () => {
    if (pending) return;
    if (!window.confirm("Restaurar localização e fuso para o padrão do servidor (.env)? Os ajustes feitos nesta tela serão descartados.")) return;
    request("DELETE", "Restaurando…", "Padrão restaurado para as próximas conversas.");
  });
  document.addEventListener("panel:route", visit);
  document.addEventListener("visibilitychange", visit);
  visit();
})();
