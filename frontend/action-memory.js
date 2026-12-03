(() => {
  const endpoint = "/api/panel/action-memory";
  const element = (name) => document.getElementById(`action-memory-${name}`);
  const view = element("view");
  const reload = element("reload");
  const feedback = element("feedback");
  const editor = element("editor");
  const form = element("form");
  const fields = form.querySelector("fieldset");
  const alias = element("alias");
  const status = element("status");
  const date = new Intl.DateTimeFormat("pt-BR", { dateStyle: "short", timeStyle: "short" });
  const errors = {
    action_memory_conflict: "A associação mudou em outra aba. Recarregue para revisar.",
    action_memory_not_found: "A associação foi excluída. Recarregue a lista.",
    action_memory_invalid: "Use letras, números, espaços, hífens ou sublinhados no nome.",
    action_memory_unavailable: "O armazenamento da memória está indisponível.",
    panel_credentials_required: "Configure as credenciais administrativas do painel para usar a memória.",
    panel_origin_rejected: "O servidor recusou a origem da alteração.",
    panel_unauthorized: "Entre com as credenciais do painel para revisar a memória.",
  };
  let editing = null;
  let editButton = null;
  let busy = false;

  function closeEditor(restoreFocus = false) {
    editor.hidden = true;
    editing = null;
    if (restoreFocus) editButton?.focus();
    editButton = null;
  }

  function openEditor(item, button) {
    editing = item;
    editButton = button;
    alias.value = item.alias;
    status.value = item.status;
    element("target").textContent = `${item.action} · ${item.entity_id}`;
    editor.hidden = false;
    alias.focus();
    alias.select();
  }

  function button(label, handler) {
    const control = document.createElement("button");
    control.type = "button";
    control.textContent = label;
    control.addEventListener("click", () => {
      if (!busy) handler(control);
    });
    return control;
  }

  function row(item) {
    const li = document.createElement("li");
    const description = document.createElement("div");
    const name = document.createElement("strong");
    const target = document.createElement("p");
    const details = document.createElement("p");
    const actions = document.createElement("div");
    name.textContent = item.alias;
    target.className = "fact-detail";
    target.textContent = `${item.action} · ${item.entity_id}`;
    details.className = "muted fact-tags";
    details.textContent = `${item.successes} execuções confirmadas · Última em ${date.format(item.last_seen * 1000)}`;
    description.append(name, target, details);
    actions.className = "profile-actions";
    actions.append(button(item.status === "suggested" ? "Revisar" : "Editar", (control) => openEditor(item, control)));
    actions.append(button("Excluir", () => {
      if (window.confirm(`Excluir a associação de ${item.alias} com ${item.entity_id}?`)) {
        request(`/${item.id}`, "DELETE", { revision: item.revision }, "Associação excluída.");
      }
    }));
    li.append(description, actions);
    return li;
  }

  function render(data) {
    alias.maxLength = data.alias_limit;
    element("learning").textContent = data.learning
      ? `O Juvenal sugere uma associação após ${data.threshold} execuções confirmadas para a mesma ação e entidade.`
      : "O aprendizado requer a integração direta com a API do Home Assistant.";
    for (const group of ["suggested", "approved", "disabled"]) {
      const items = data.items.filter((item) => item.status === group);
      element(group).replaceChildren(...items.map(row));
      element(`${group}-empty`).hidden = items.length > 0;
    }
  }

  async function request(route = "", method = "GET", body, message = "") {
    if (busy) return;
    busy = true;
    reload.disabled = fields.disabled = true;
    feedback.textContent = method === "GET" ? "Carregando associações." : "Salvando alteração.";
    try {
      const response = await fetch(endpoint + route, {
        method,
        cache: "no-store",
        headers: { "Content-Type": "application/json", "X-Juvenal-Action-Memory": "1" },
        body: body ? JSON.stringify(body) : undefined,
      });
      const data = await response.json();
      if (!response.ok) throw new Error(data.error);
      closeEditor();
      render(data);
      feedback.textContent = message;
      if (method !== "GET" && !view.hidden) reload.focus();
    } catch (error) {
      feedback.textContent = errors[error.message] || "Não foi possível acessar a memória. Tente novamente.";
    } finally {
      busy = false;
      reload.disabled = fields.disabled = false;
    }
  }

  reload.addEventListener("click", () => request());
  element("cancel").addEventListener("click", () => closeEditor(true));
  form.addEventListener("submit", (event) => {
    event.preventDefault();
    if (!editing) return;
    request(`/${editing.id}`, "PATCH", {
      revision: editing.revision,
      alias: alias.value.trim().replace(/\s+/g, " "),
      status: status.value,
    }, "Associação salva.");
  });

  function visit() {
    if (!view.hidden) request();
  }
  document.addEventListener("panel:route", visit);
  visit();
})();
