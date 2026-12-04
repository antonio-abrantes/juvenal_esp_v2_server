(() => {
  const endpoint = "/api/panel/esp-audio";
  const view = document.getElementById("live-view");
  const byId = (name) => document.getElementById(`esp-${name}`);
  const reload = byId("audio-reload");
  const feedback = byId("audio-feedback");
  const restoreGain = byId("gain-default");
  const meter = byId("input-level");
  const meterValue = byId("input-level-value");
  const clipping = byId("input-clipping");
  const errors = {
    esp_audio_not_configured: "Configure o IP e as credenciais do painel do ESP32 no servidor.",
    esp_audio_configuration_invalid: "Confira o IP local e as credenciais do ESP32 na configuração do servidor.",
    esp_audio_offline: "ESP32 indisponível pela rede.",
    esp_audio_auth_failed: "O ESP32 recusou as credenciais do painel local.",
    esp_audio_unavailable: "A API de volume está indisponível nesta placa.",
    esp_audio_gain_unsupported: "Esta versão do firmware oferece apenas o ajuste de volume.",
    esp_audio_rate_limited: "Aguarde um instante entre ajustes.",
    esp_audio_readback_unavailable: "Ajuste enviado. Aguardando confirmação da placa.",
    panel_credentials_required: "Configure as credenciais administrativas do painel do Juvenal.",
    panel_origin_rejected: "O servidor recusou a origem do ajuste.",
  };
  const formatGain = new Intl.NumberFormat("pt-BR", { maximumFractionDigits: 2, minimumFractionDigits: 2 });
  let snapshot = null;
  let busy = false;
  let pollTimer;
  let meterTimer;
  let clipTimer;

  const controls = [
    { name: "volume", field: "volume", format: (value) => `${value}%` },
    { name: "gain", field: "mic_gain_percent", format: (value) => `${formatGain.format(value / 100)}×` },
  ].map((control) => ({
    ...control,
    input: byId(control.name),
    output: byId(`${control.name}-value`),
    status: byId(`${control.name}-status`),
    button: byId(`${control.name}-apply`),
    form: byId(`${control.name}-form`),
    draft: null,
  }));
  const gainControl = controls.find((control) => control.name === "gain");

  function current(control) {
    if (!snapshot) return null;
    return control.name === "volume"
      ? { percent: snapshot.volume, persisted: snapshot.persisted, min: 0, max: 100 }
      : snapshot.mic_gain;
  }

  function render() {
    reload.disabled = busy;
    for (const control of controls) {
      const state = current(control);
      if (state) {
        control.input.min = state.min;
        control.input.max = state.max;
        if (control.draft !== null && (control.draft < state.min || control.draft > state.max
            || control.draft === state.percent)) {
          control.draft = null;
        }
        control.input.value = control.draft ?? state.percent;
        control.output.value = control.format(Number(control.input.value));
        const timing = control.name === "gain" ? "A partir da próxima escuta" : "Aplicado no ESP32";
        const saving = state.persisted ? "Salvo na placa" : "Aguardando gravação na placa";
        const applied = control.draft !== null ? `Atual ${control.format(state.percent)} · ` : "";
        control.status.textContent = `${applied}${timing} · ${saving}`;
      } else {
        control.output.value = "—";
        control.status.textContent = snapshot ? "Requer firmware com ajuste de ganho." : "";
      }
      control.input.disabled = !state || busy;
      control.button.disabled = !state || busy || control.draft === null;
    }
    const gain = current(gainControl);
    restoreGain.disabled = busy || !gain || (gain.percent === gain.default && gainControl.draft === null);
  }

  function schedule() {
    clearTimeout(pollTimer);
    if (view.hidden || document.hidden) return;
    const saving = snapshot && (!snapshot.persisted || snapshot.mic_gain?.persisted === false);
    pollTimer = setTimeout(() => refresh(), saving ? 2000 : 12000);
  }

  async function refresh(control = null, requested = control?.draft) {
    if (busy) return;
    clearTimeout(pollTimer);
    busy = true;
    if (control || !snapshot) feedback.textContent = control ? "Confirmando ajuste no ESP32." : "Consultando o ESP32.";
    render();
    try {
      const options = { cache: "no-store" };
      if (control) {
        options.method = "POST";
        options.headers = { "Content-Type": "application/json", "X-Juvenal-ESP-Audio": "1" };
        options.body = JSON.stringify({ [control.field]: requested });
      }
      const response = await fetch(endpoint, options);
      const data = await response.json();
      if (!response.ok) throw new Error(data.error);
      snapshot = data;
      if (control && current(control)?.percent === requested) control.draft = null;
      feedback.textContent = control && current(control)?.percent !== requested
        ? "O valor retornado pela placa diverge do ajuste solicitado. Confira o valor atual." : "";
    } catch (error) {
      if (!control || ["esp_audio_offline", "esp_audio_auth_failed", "esp_audio_readback_unavailable"].includes(error.message)) {
        snapshot = null;
      }
      feedback.textContent = errors[error.message] || "Falha ao consultar ou ajustar o áudio do ESP32.";
    } finally {
      busy = false;
      render();
      schedule();
    }
  }

  function resetMeter() {
    clearTimeout(meterTimer);
    clearTimeout(clipTimer);
    meter.value = 0;
    meterValue.textContent = "Aguardando captura do ESP32";
    clipping.hidden = true;
  }

  for (const control of controls) {
    control.input.addEventListener("input", () => {
      control.draft = Number(control.input.value);
      render();
    });
    control.form.addEventListener("submit", (event) => {
      event.preventDefault();
      if (control.draft !== null && current(control)) refresh(control);
    });
  }
  reload.addEventListener("click", () => refresh());
  restoreGain.addEventListener("click", () => {
    const gain = current(gainControl);
    if (gain) refresh(gainControl, gain.default);
  });
  document.addEventListener("esp-input-stop", resetMeter);
  document.addEventListener("esp-input-level", ({ detail }) => {
    if (!Number.isInteger(detail.rms) || detail.rms < 0 || detail.rms > 32768 || document.hidden) return;
    const db = detail.rms ? Math.round(20 * Math.log10(detail.rms / 32768)) : -Infinity;
    meter.value = Math.max(0, db + 60);
    meterValue.textContent = db <= -60 ? "Abaixo de −60 dBFS" : `${db} dBFS RMS`;
    if (detail.clipped) {
      clipping.hidden = false;
      clearTimeout(clipTimer);
      clipTimer = setTimeout(() => { clipping.hidden = true; }, 600);
    }
    clearTimeout(meterTimer);
    meterTimer = setTimeout(resetMeter, 800);
  });

  function visit() {
    clearTimeout(pollTimer);
    if (view.hidden || document.hidden) resetMeter();
    else refresh();
  }
  document.addEventListener("panel:route", visit);
  document.addEventListener("visibilitychange", visit);
  visit();
})();
