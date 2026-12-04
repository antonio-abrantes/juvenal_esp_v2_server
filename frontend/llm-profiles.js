(() => {
  const byId = (id) => document.getElementById(id);
  const view = byId("llm-profiles-view");
  const list = byId("llm-list");
  const form = byId("llm-profile-form");
  const provider = byId("llm-provider");
  const destination = byId("llm-destination");
  const model = byId("llm-model");
  const credential = byId("llm-credential");
  const key = byId("llm-key");
  const tools = byId("llm-tools");
  const pageFeedback = byId("llm-profiles-feedback");
  const feedback = byId("llm-profile-feedback");
  const path = "/api/panel/llm-profiles";
  const messages = {
    panel_credentials_required: "Configure usuário e senha do painel no servidor.",
    panel_unauthorized: "Entre com as credenciais do painel do servidor.",
    panel_origin_rejected: "Use o endereço do próprio painel para salvar.",
    llm_profiles_https_required: "O servidor está configurado para administrar perfis somente por HTTPS.",
    llm_profiles_storage_unavailable: "Armazenamento dos perfis indisponível.",
    llm_profiles_revision_conflict: "Os perfis mudaram em outra aba. Recarregue para continuar.",
    llm_profile_destination_blocked: "Escolha um destino aprovado no servidor.",
    llm_profile_credential_required: "Informe uma chave válida ou selecione a credencial do servidor para esse destino.",
    llm_profile_test_text_required: "Teste a resposta textual antes de ativar.",
    llm_profile_initialization_failed: "O servidor não conseguiu preparar o perfil.",
    llm_profile_probe_busy: "Aguarde o teste anterior terminar.",
    llm_profile_model_invalid: "Informe o identificador do modelo no provedor.",
    llm_profile_limit: "O limite de perfis salvos foi atingido.",
  };
  const testMessages = {
    untested: "Pendente", unsupported: "Indisponível nesse adaptador",
    provider_timeout: "Tempo esgotado", provider_request_failed: "Falha de conexão",
    provider_empty_response: "Resposta vazia", provider_http_401: "Credencial recusada",
    provider_http_403: "Acesso recusado", provider_http_404: "Destino ou modelo indisponível",
    provider_http_429: "Limite do provedor", probe_unexpected_tool: "Chamada estruturada não confirmada",
    provider_http_400: "Requisição recusada pelo provedor",
  };
  const toolReasons = {
    tools_disabled: "Desativadas no servidor",
    profile_tools_unavailable: "Desativadas ou ainda não confirmadas no perfil",
    provider_model_tools_unconfirmed: "Capacidade pendente no padrão do servidor",
    structured_adapter_unavailable: "Adaptador sem chamadas estruturadas",
  };
  let state;
  let editing;
  let pending = false;
  let dirty = false;

  function show(target, value = "", error = false) {
    target.textContent = value;
    target.classList.toggle("error", error);
  }

  function element(tag, value, className = "") {
    const node = document.createElement(tag);
    node.textContent = value;
    node.className = className;
    return node;
  }

  function controls() {
    const enabled = Boolean(state?.writable && !state.storage_locked && !pending);
    byId("llm-profiles-reload").disabled = pending;
    byId("llm-restore").disabled = !enabled || !state.saved_selection_id;
    byId("llm-new").disabled = !enabled || state.profiles.length >= state.max_profiles;
    byId("llm-profile-fields").disabled = !enabled;
    for (const button of list.querySelectorAll("button")) {
      button.disabled = !enabled || button.dataset.disabled === "true";
    }
    return enabled;
  }

  function action(label, handler, disabled = false) {
    const button = element("button", label);
    button.type = "button";
    button.dataset.disabled = String(disabled);
    button.addEventListener("click", handler);
    return button;
  }

  function outcome(code, kind) {
    return code === "ok" ? (kind === "text" ? "Resposta recebida" : "Chamada confirmada")
      : testMessages[code] || `Falhou (${code})`;
  }

  function render() {
    const selected = state.selected;
    const source = selected ? `${selected.name} · ${selected.model} · perfil do painel`
      : state.base ? `${state.base.provider} · ${state.base.model} · padrão do servidor` : "Servidor iniciando.";
    byId("llm-selection").textContent = source;
    byId("llm-effective-tools").textContent = state.tool_calling.available
      ? "Chamadas de ferramentas habilitadas no provedor."
      : toolReasons[state.tool_calling.reason] || "Chamadas de ferramentas indisponíveis.";
    const running = state.running;
    byId("llm-running").textContent = running
      ? `Sessão em andamento com ${running.provider} · ${running.model}. ${running.uses_selection ? "" : "A seleção vale na próxima sessão."}`
      : "Esta seleção será usada na próxima sessão.";
    const warning = state.warning || (!state.writable ? "llm_profiles_https_required" : "");
    show(pageFeedback, warning ? messages[warning] || "O perfil selecionado está indisponível. Usando o padrão do servidor." : "",
      Boolean(warning));
    byId("llm-count").textContent = state.profiles.length
      ? `${state.profiles.length} de ${state.max_profiles} perfis` : "Nenhum perfil salvo.";
    list.replaceChildren(...state.profiles.map((item) => {
      const row = document.createElement("li");
      const description = document.createElement("div");
      const title = element("div", "", "fact-heading");
      title.append(element("strong", item.name));
      const isSelected = selected?.id === item.id;
      if (isSelected) title.append(element("span", state.selection_has_draft ? "Alterações aguardam ativação" : "Selecionado", "fact-active muted"));
      const label = state.providers.find((entry) => entry.id === item.provider)?.name || item.provider;
      const keyStatus = item.has_key ? "Credencial disponível" : "Sem chave de API";
      description.append(title, element("p", `${label} · ${item.model} · ${keyStatus}`, "muted"));
      if (!item.destination_available) description.append(element("p", "Destino indisponível na política atual.", "muted"));
      description.append(
        element("p", `Texto · ${outcome(item.text_test, "text")}`, "muted"),
        element("p", `Ferramentas · ${outcome(item.tools_test, "tools")}${item.tools_requested ? "" : " · desativadas no perfil"}`, "muted"),
      );
      const buttons = element("div", "", "profile-actions llm-profile-list-actions");
      buttons.append(
        action("Editar", () => openForm(item)),
        action("Testar texto", () => sendAction(`/${item.id}/probe/text`, "Teste de texto concluído."), !item.destination_available),
        action("Testar ferramentas", () => sendAction(`/${item.id}/probe/tools`, "Teste de ferramentas concluído."),
          !item.destination_available || item.provider === "webhook"),
        action("Ativar", () => sendAction(`/${item.id}/activate`, "Perfil selecionado para a próxima sessão."),
          !item.destination_available || item.text_test !== "ok" || (isSelected && !state.selection_has_draft)),
        action("Excluir", () => {
          const prompt = state.saved_selection_id === item.id
            ? `Excluir “${item.name}” e restaurar o padrão para a próxima sessão?` : `Excluir “${item.name}”?`;
          if (window.confirm(prompt)) sendAction(`/${item.id}`, "Perfil excluído.", "DELETE", () => {
            if (editing?.id === item.id) closeForm();
          });
        }),
      );
      row.append(description, buttons);
      return row;
    }));
    controls();
  }

  function describeKey() {
    const stored = credential.value === "stored";
    const canKeep = Boolean(editing?.credential === "stored" && editing.provider === provider.value
      && editing.destination === destination.value && editing.has_key);
    byId("llm-key-label").hidden = !stored;
    key.required = stored && !canKeep;
    byId("llm-key-hint").textContent = stored && canKeep
      ? "Deixe o campo da chave vazio para manter a credencial salva neste destino." : "";
  }

  function setCredentials(preferred) {
    const definition = state.providers.find((item) => item.id === provider.value);
    const route = definition?.destinations.find((item) => item.id === destination.value);
    const options = [];
    if (route?.environment_key) options.push(new Option("Usar credencial do servidor", "environment"));
    options.push(new Option("Salvar chave própria", "stored"));
    if (definition?.optional_credential) options.push(new Option("Sem chave de API", "none"));
    credential.replaceChildren(...options);
    if (options.some((option) => option.value === preferred)) credential.value = preferred;
    describeKey();
  }

  function setProvider(item) {
    const definition = state.providers.find((entry) => entry.id === provider.value);
    const routes = definition?.destinations || [];
    destination.replaceChildren(...routes.map((route) => new Option(route.label, route.id)));
    if (item && routes.some((route) => route.id === item.destination)) destination.value = item.destination;
    const webhook = provider.value === "webhook";
    byId("llm-model-label").hidden = webhook;
    byId("llm-tools-label").hidden = webhook;
    model.required = !webhook;
    model.value = item?.model || definition?.model || "";
    tools.checked = !webhook && Boolean(item?.tools_requested);
    setCredentials(item?.credential);
  }

  function openForm(item = null) {
    if (dirty && !window.confirm("Descartar a edição em aberto?")) return;
    editing = item;
    dirty = false;
    provider.replaceChildren(...state.providers.filter((entry) => entry.destinations.length)
      .map((entry) => new Option(entry.name, entry.id)));
    if (item && [...provider.options].some((option) => option.value === item.provider)) provider.value = item.provider;
    key.value = "";
    byId("llm-name").value = item?.name || "";
    byId("llm-profile-form-title").textContent = item ? "Editar perfil" : "Novo perfil";
    setProvider(item?.provider === provider.value ? item : null);
    form.hidden = false;
    byId("llm-name").focus();
  }

  function closeForm() {
    form.hidden = true;
    key.value = "";
    editing = null;
    dirty = false;
  }

  async function load() {
    if (pending || (dirty && !window.confirm("Recarregar e descartar a edição em aberto?"))) return;
    pending = true;
    controls();
    show(pageFeedback, "Carregando perfis…");
    try {
      const response = await fetch(path, { credentials: "same-origin", cache: "no-store" });
      const data = await response.json();
      if (!response.ok) throw new Error(messages[data.error] || "Não foi possível carregar os perfis.");
      state = data;
      closeForm();
      show(feedback);
      render();
    } catch (error) {
      show(pageFeedback, error.message, true);
    } finally {
      pending = false;
      controls();
    }
  }

  async function change(route, method, body, message, onSaved) {
    if (pending || !state?.writable || state.storage_locked) return;
    pending = true;
    controls();
    show(feedback, route.includes("/probe/") ? "Testando provedor…" : "Salvando…");
    try {
      const headers = { "X-Juvenal-LLM-Profiles": "1" };
      if (body) headers["Content-Type"] = "application/json";
      const url = path + route + (body ? "" : `?revision=${encodeURIComponent(state.revision)}`);
      const response = await fetch(url, { method, headers, body, credentials: "same-origin", cache: "no-store" });
      const data = await response.json();
      if (!response.ok) throw new Error(messages[data.error] || "Não foi possível concluir a operação.");
      state = data;
      if (onSaved) onSaved();
      render();
      show(feedback, message);
    } catch (error) {
      show(feedback, error.message, true);
    } finally {
      pending = false;
      controls();
    }
  }

  function sendAction(route, message, method = "POST", onSaved) {
    change(route, method, null, message, onSaved);
  }

  byId("llm-profiles-reload").addEventListener("click", load);
  byId("llm-new").addEventListener("click", () => openForm());
  byId("llm-cancel").addEventListener("click", closeForm);
  byId("llm-restore").addEventListener("click", () => {
    if (window.confirm("Usar o provedor padrão do servidor a partir da próxima sessão? Os perfis salvos continuam disponíveis.")) {
      sendAction("/restore", "Padrão selecionado para a próxima sessão.");
    }
  });
  provider.addEventListener("change", () => {
    key.value = "";
    setProvider();
  });
  destination.addEventListener("change", () => {
    key.value = "";
    setCredentials(credential.value);
  });
  credential.addEventListener("change", () => {
    key.value = "";
    describeKey();
  });
  form.addEventListener("input", () => { dirty = true; });
  form.addEventListener("submit", (event) => {
    event.preventDefault();
    const data = { id: editing?.id || "", name: byId("llm-name").value, provider: provider.value,
      destination: destination.value, model: model.value, credential: credential.value,
      api_key: credential.value === "stored" ? key.value : "", tools_requested: tools.checked };
    change("", "PUT", JSON.stringify({ revision: state.revision, profile: data }), "Perfil salvo.", closeForm);
  });
  function visit() {
    if (!view.hidden && !state && !pending) load();
  }
  document.addEventListener("panel:route", visit);
  visit();
})();
