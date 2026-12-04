(() => {
  const byId = (id) => document.getElementById(id);
  const view = byId("settings-view");
  const form = byId("context-retention");
  const fields = byId("context-retention-fields");
  const value = byId("context-retention-value");
  const unit = byId("context-retention-unit");
  const restore = byId("context-retention-restore");
  const source = byId("context-retention-source");
  const feedback = byId("context-retention-feedback");
  const path = "/api/panel/context/retention";
  const units = [[86400, "dia", "dias"], [3600, "hora", "horas"], [60, "minuto", "minutos"]];
  const messages = {
    panel_credentials_required: "Configure o usuário e a senha do painel no servidor.",
    panel_unauthorized: "Entre com as credenciais do painel do servidor.",
    panel_origin_rejected: "Abra o painel pelo endereço do próprio servidor para salvar.",
    context_retention_invalid: "Escolha uma duração entre 1 minuto e 7 dias.",
    context_storage_unavailable: "A preferência de retenção está indisponível no servidor.",
  };
  let data = null;
  let pending = false;
  let dirty = false;

  function status(message, error = false) {
    feedback.textContent = message;
    feedback.classList.toggle("error", error);
  }

  function duration(seconds) {
    for (const [factor, singular, plural] of units) {
      if (seconds % factor === 0) {
        const amount = seconds / factor;
        return `${amount} ${amount === 1 ? singular : plural}`;
      }
    }
    return `${seconds.toLocaleString("pt-BR")} s`;
  }

  function render() {
    if (!dirty) {
      const seconds = data.saved_seconds ?? data.base_seconds;
      const factor = units.find(([divisor]) => seconds % divisor === 0)?.[0] ?? 60;
      unit.value = String(factor);
      value.value = String(Number((seconds / factor).toFixed(7)));
    }
    const origin = data.saved_seconds !== null && data.automation_available
      ? "Salvo pelo painel" : "Padrão do servidor";
    source.textContent = `Retenção efetiva de ${duration(data.effective_seconds)} · ${origin}.`
      + (data.automation_available ? "" : " A integração direta do Home Assistant está indisponível para este perfil.");
    restore.disabled = data.saved_seconds === null && !data.warning && !dirty;
  }

  async function request(method = "GET", seconds) {
    if (pending) return;
    pending = true;
    const writing = method !== "GET";
    if (writing) fields.disabled = true;
    status(method === "GET" ? "Consultando." : method === "PUT" ? "Salvando." : "Restaurando.");
    try {
      const url = method === "PUT" ? `${path}?seconds=${encodeURIComponent(seconds)}` : path;
      const result = await fetch(url, {
        method, credentials: "same-origin", cache: "no-store", headers: { "X-Juvenal-Context": "1" },
      });
      const payload = await result.json();
      if (!result.ok) throw new Error(messages[payload.error] || "Não foi possível consultar ou salvar a retenção.");
      data = payload;
      if (writing) dirty = false;
      render();
      const saved = data.automation_available ? "Ajuste salvo para as próximas conversas."
        : "Ajuste salvo para quando a integração estiver disponível.";
      status(messages[data.warning] || (method === "PUT" ? saved : ""), Boolean(data.warning));
    } catch (error) {
      status(error.message, true);
    } finally {
      pending = false;
      fields.disabled = !data;
    }
  }

  function visit() {
    if (!view.hidden && !document.hidden) request();
  }

  form.addEventListener("input", () => {
    dirty = true;
    restore.disabled = false;
  });
  form.addEventListener("submit", (event) => {
    event.preventDefault();
    if (!data) return;
    const seconds = Math.round(value.valueAsNumber * Number(unit.value));
    if (!Number.isFinite(seconds) || seconds < data.min_seconds || seconds > data.max_seconds) {
      status(messages.context_retention_invalid, true);
      return;
    }
    request("PUT", seconds);
  });
  restore.addEventListener("click", () => request("DELETE"));
  document.addEventListener("panel:route", visit);
  document.addEventListener("visibilitychange", visit);
  visit();
})();
