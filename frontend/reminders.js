(() => {
  const element = (name) => document.getElementById(`reminder-${name}`);
  const view = document.getElementById("reminders-view");
  const list = element("list");
  const form = element("form");
  const fields = element("fields");
  const text = element("text");
  const when = element("when");
  const cancel = element("cancel");
  const reload = element("reload");
  const feedback = element("feedback");
  const endpoint = "/api/panel/reminders";
  const statusLabels = {
    scheduled: "Agendado", sending: "Em entrega", delivered: "Entregue",
    accepted: "Aceito pelo endpoint", expired: "Expirado", failed: "Falha na entrega",
    unknown: "Entrega não confirmada",
  };
  const errors = {
    panel_credentials_required: "Configure as credenciais do painel no servidor.",
    panel_unauthorized: "Entre com as credenciais do painel.",
    panel_origin_rejected: "Abra o painel pelo endereço do próprio servidor.",
    reminder_conflict: "O lembrete mudou, está em entrega ou já existe nesse horário. Atualize a lista.",
    reminder_date_invalid: "Confira a data e o horário.",
    reminder_date_ambiguous: "Escolha outro horário. Há uma mudança de fuso nesse horário.",
    reminder_due_out_of_range: "Informe um horário futuro nos próximos dez anos.",
    reminder_text_invalid: "Informe um texto de até 240 caracteres.",
    reminder_limit: "O limite foi atingido. Exclua um lembrete antigo.",
    reminder_storage_unavailable: "O armazenamento dos lembretes está indisponível.",
  };
  const deliveryMessages = {
    events_disabled: "Ative as notificações proativas no servidor para receber avisos no ESP32.",
    events_api_key_missing: "Configure a chave das notificações proativas para receber avisos no ESP32.",
    notification_device_token_missing: "Configure o token do ESP32 para entregar os avisos.",
    notification_device_offline_or_incompatible: "O ESP32 está desconectado ou indisponível para notificações.",
    notification_speaker_unavailable: "A saída de som do ESP32 está indisponível.",
    local_output_unavailable: "A saída de voz local está indisponível.",
    endpoint_not_configured: "O endpoint de saída de voz precisa ser configurado.",
  };
  let editing = null;
  let busy = false;
  let loaded = false;

  function openEditor(item = null) {
    editing = item;
    element("form-title").textContent = item ? "Editar lembrete" : "Novo lembrete";
    text.value = item?.text || "";
    when.value = item?.local_when || "";
    cancel.hidden = !item;
    if (item) text.focus();
  }

  function create(tag, label, className = "") {
    const node = document.createElement(tag);
    node.textContent = label;
    node.className = className;
    return node;
  }

  function button(label, handler, disabled) {
    const node = create("button", label);
    node.type = "button";
    node.disabled = disabled;
    node.addEventListener("click", () => { if (!busy) handler(); });
    return node;
  }

  function render(data) {
    element("timezone").textContent = data.timezone
      ? `Fuso do servidor: ${data.timezone}` : "Horário local do servidor";
    const delivery = element("delivery");
    delivery.hidden = !data.delivery_reason;
    delivery.textContent = deliveryMessages[data.delivery_reason] || "A saída de avisos está indisponível no momento.";
    element("empty").hidden = data.reminders.length > 0;
    list.replaceChildren(...data.reminders.map((item) => {
      const row = create("li", "");
      const [day, time] = item.local_when.split("T");
      const dateLabel = `${day.split("-").reverse().join("/")} às ${time.slice(0, 5)}`;
      const info = create("div", "");
      info.append(create("strong", item.text), create("p",
        `${dateLabel} · ${statusLabels[item.status] || item.status}`, "muted"));
      const actions = create("div", "", "profile-actions");
      actions.append(
        button("Editar", () => openEditor(item), item.status !== "scheduled"),
        button("Excluir", () => {
          if (window.confirm(`Excluir o lembrete “${item.text}”, de ${dateLabel}?`)) {
            update("DELETE", item, { revision: item.revision }, "Lembrete excluído.");
          }
        }, item.status === "sending"),
      );
      row.append(info, actions);
      return row;
    }));
  }

  async function request(method = "GET", item = null, data) {
    const response = await fetch(endpoint + (item ? `/${item.id}` : ""), {
      method, credentials: "same-origin", cache: "no-store",
      headers: { "Content-Type": "application/json", "X-Juvenal-Reminders": "1" },
      body: data ? JSON.stringify(data) : undefined,
    });
    const result = await response.json();
    if (!response.ok) throw new Error(result.error);
    return result;
  }

  async function update(method = "GET", item = null, data, message = "") {
    if (busy) return;
    busy = reload.disabled = fields.disabled = true;
    feedback.textContent = "";
    try {
      if (method !== "GET") {
        await request(method, item, data);
        openEditor();
      }
      render(await request());
      loaded = true;
      feedback.textContent = message;
    } catch (error) {
      feedback.textContent = errors[error.message] || "Não foi possível acessar os lembretes.";
    } finally {
      busy = reload.disabled = false;
      fields.disabled = !loaded;
    }
  }

  form.addEventListener("submit", (event) => {
    event.preventDefault();
    const body = { text: text.value.trim(), when: when.value };
    if (editing) body.revision = editing.revision;
    update(editing ? "PATCH" : "POST", editing, body, "Lembrete salvo.");
  });
  cancel.addEventListener("click", () => { openEditor(); text.focus(); });
  reload.addEventListener("click", () => update());
  function visit() { if (!view.hidden) update(); }
  document.addEventListener("panel:route", visit);
  visit();
})();
