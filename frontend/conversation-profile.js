(() => {
  const byId = (id) => document.getElementById(id);
  const view = byId("personality-view");
  const notice = byId("profile-feedback");
  const reload = byId("profile-reload");
  const personaForm = byId("persona-form");
  const personaFields = byId("persona-fields");
  const personaRestore = byId("persona-restore");
  const personaNotice = byId("persona-feedback");
  const personaInputs = {
    tone: byId("persona-tone"),
    behavior: byId("persona-behavior"),
    preferences: byId("persona-preferences"),
  };
  const factForm = byId("fact-form");
  const factFields = byId("fact-fields");
  const factNotice = byId("fact-feedback");
  const factList = byId("fact-list");
  const search = byId("fact-search");
  const factNew = byId("fact-new");
  const keyInput = byId("fact-key");
  const detailInput = byId("fact-detail");
  const tagsInput = byId("fact-tags");
  const enabledInput = byId("fact-enabled");
  const path = "/api/panel/personalidade";
  const errors = {
    panel_credentials_required: "Configure o usuário e a senha do painel no servidor.",
    panel_unauthorized: "Entre com as credenciais do painel do servidor.",
    panel_origin_rejected: "Abra o painel pelo endereço do próprio servidor para salvar.",
    profile_revision_conflict: "Outra edição foi salva. Recarregue a página de Personalidade e revise antes de salvar.",
    profile_duplicate_key: "Já existe um fato com essa chave.",
    profile_fact_limit: "O limite de fatos cadastrados foi atingido.",
    profile_text_invalid: "Confira os campos obrigatórios, os caracteres e o tamanho dos textos.",
    profile_tags_invalid: "Use até seis tags diferentes com no máximo 32 caracteres cada.",
    profile_size_limit: "O cadastro excede o tamanho permitido.",
    profile_storage_unavailable: "O armazenamento da personalidade e dos fatos está indisponível.",
  };
  let current;
  let editingKey = null;
  let pending = false;
  let personaDirty = false;
  let factDirty = false;

  function feedback(target, message = "", error = false) {
    target.textContent = message;
    target.classList.toggle("error", error);
  }

  function writable() {
    return Boolean(current && !current.warning && !pending);
  }

  function updateControls() {
    const locked = !writable();
    reload.disabled = pending;
    personaFields.disabled = locked;
    personaRestore.disabled = current?.source !== "panel" && !personaDirty;
    factFields.disabled = locked;
    search.disabled = !current || pending;
    factNew.disabled = locked || current.facts.length >= current.max_facts;
    for (const button of factList.querySelectorAll("button")) button.disabled = locked;
  }

  async function request(document) {
    const options = { credentials: "same-origin", cache: "no-store" };
    if (document) {
      options.method = "PUT";
      options.headers = { "Content-Type": "application/json", "X-Juvenal-Personality": "1" };
      options.body = JSON.stringify(document);
    }
    const response = await fetch(path, options);
    const data = await response.json();
    if (!response.ok) throw new Error(errors[data.error] || "Não foi possível carregar ou salvar as preferências.");
    return data;
  }

  function element(tag, text, className = "") {
    const result = document.createElement(tag);
    result.textContent = text;
    result.className = className;
    return result;
  }

  function action(label, onClick) {
    const button = element("button", label);
    button.type = "button";
    button.addEventListener("click", onClick);
    return button;
  }

  function factRow(fact) {
    const row = document.createElement("li");
    const description = document.createElement("div");
    const heading = element("div", "", "fact-heading");
    heading.append(element("strong", fact.key),
      element("span", fact.enabled ? "Ativo" : "Desativado", fact.enabled ? "fact-active muted" : "muted"));
    description.append(heading, element("p", fact.detail, "fact-detail"));
    if (fact.tags.length) description.append(element("p", fact.tags.join(" · "), "muted fact-tags"));
    const controls = element("div", "", "profile-actions");
    controls.append(
      action("Editar", () => openFact(fact)),
      action(fact.enabled ? "Desativar" : "Ativar", () => toggleFact(fact)),
      action("Excluir", () => deleteFact(fact)),
    );
    row.append(description, controls);
    return row;
  }

  function normalized(value) {
    return value.normalize("NFD").replace(/\p{M}/gu, "").toLocaleLowerCase("pt-BR");
  }

  function renderFacts() {
    const query = normalized(search.value.trim());
    const matching = current.facts.filter((fact) =>
      [fact.key, fact.detail, ...fact.tags].some((value) => normalized(value).includes(query))
    );
    matching.sort((a, b) => a.key.localeCompare(b.key, "pt-BR"));
    factList.replaceChildren(...matching.map(factRow));
    const count = current.facts.length;
    let message = matching.length ? `${matching.length} de ${count} fatos` : "Nenhum fato corresponde à busca.";
    if (!count) message = "Nenhum fato cadastrado.";
    if (count >= current.max_facts) message += ` Limite de ${current.max_facts} fatos atingido.`;
    byId("fact-results").textContent = message;
  }

  function renderPersona() {
    byId("persona-source").textContent = current.source === "panel" ? "Prompt base + ajustes do painel" : "Prompt base em uso";
    if (!personaDirty) {
      for (const [key, input] of Object.entries(personaInputs)) input.value = current.personality[key];
    }
  }

  function closeFact() {
    factForm.hidden = true;
    editingKey = null;
    factDirty = false;
  }

  function openFact(fact) {
    if (!writable() || (factDirty && !window.confirm("Descartar a edição do fato atual?"))) return;
    editingKey = fact?.key ?? null;
    factDirty = false;
    byId("fact-form-title").textContent = fact ? "Editar fato" : "Novo fato";
    keyInput.value = fact?.key ?? "";
    detailInput.value = fact?.detail ?? "";
    tagsInput.value = fact?.tags.join(", ") ?? "";
    enabledInput.checked = fact?.enabled ?? true;
    factForm.hidden = false;
    keyInput.focus();
  }

  async function load() {
    if (pending) return;
    if ((personaDirty || factDirty) && !window.confirm("Recarregar e descartar as edições em aberto?")) return;
    pending = true;
    updateControls();
    feedback(notice, "Carregando preferências…");
    try {
      current = await request();
      personaDirty = false;
      closeFact();
      renderPersona();
      renderFacts();
      feedback(personaNotice);
      feedback(factNotice);
      feedback(notice, current.warning ? errors[current.warning] : "", Boolean(current.warning));
    } catch (error) {
      feedback(notice, error.message, true);
    } finally {
      pending = false;
      updateControls();
    }
  }

  async function save(personality, facts, target, message, onSaved) {
    if (!writable()) return;
    pending = true;
    updateControls();
    feedback(target, "Salvando…");
    try {
      current = await request({ revision: current.revision, personality, facts });
      if (onSaved) onSaved();
      renderPersona();
      renderFacts();
      feedback(notice);
      feedback(target, message);
    } catch (error) {
      feedback(target, error.message, true);
    } finally {
      pending = false;
      updateControls();
    }
  }

  function toggleFact(fact) {
    const facts = current.facts.map((item) => item === fact ? { ...item, enabled: !item.enabled } : item);
    save(current.personality, facts, factNotice, fact.enabled ? "Fato desativado." : "Fato ativado.", () => {
      if (editingKey === fact.key) enabledInput.checked = !fact.enabled;
    });
  }

  function deleteFact(fact) {
    if (!writable() || !window.confirm(`Excluir “${fact.key}” do cadastro?`)) return;
    const facts = current.facts.filter((item) => item !== fact);
    save(current.personality, facts, factNotice, "Fato excluído.", () => {
      if (editingKey === fact.key) closeFact();
    });
  }

  personaForm.addEventListener("input", () => {
    personaDirty = true;
    personaRestore.disabled = false;
  });
  personaForm.addEventListener("submit", (event) => {
    event.preventDefault();
    if (!writable()) return;
    const personality = Object.fromEntries(Object.entries(personaInputs).map(([key, input]) => [key, input.value]));
    save(personality, current.facts, personaNotice, "Personalidade salva para a próxima fala.",
      () => { personaDirty = false; });
  });
  personaRestore.addEventListener("click", () => {
    if (!writable() || !window.confirm("Restaurar a personalidade do prompt base? Os ajustes deste formulário serão descartados.")) return;
    save({ tone: "", behavior: "", preferences: "" }, current.facts, personaNotice, "Personalidade padrão restaurada.",
      () => { personaDirty = false; });
  });
  factNew.addEventListener("click", () => openFact());
  search.addEventListener("input", () => {
    renderFacts();
    updateControls();
  });
  byId("fact-cancel").addEventListener("click", () => {
    closeFact();
    (factNew.disabled ? search : factNew).focus();
  });
  factForm.addEventListener("input", () => { factDirty = true; });
  factForm.addEventListener("submit", (event) => {
    event.preventDefault();
    if (!writable()) return;
    const fact = { key: keyInput.value, detail: detailInput.value,
      tags: tagsInput.value.split(",").map((tag) => tag.trim()).filter(Boolean), enabled: enabledInput.checked };
    const facts = editingKey === null ? [...current.facts, fact]
      : current.facts.map((item) => item.key === editingKey ? fact : item);
    save(current.personality, facts, factNotice, "Fato salvo.", closeFact);
  });
  reload.addEventListener("click", load);
  function visit() {
    if (!view.hidden && !current && !pending) load();
  }
  document.addEventListener("panel:route", visit);
  visit();
})();
