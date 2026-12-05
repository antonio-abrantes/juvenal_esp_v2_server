# Juvenal Server

Servidor Python do assistente de voz **Juvenal**, desenvolvido por Antônio Abrantes. Centraliza transcrição, conversa com IA, contexto e entrega da resposta. Pode funcionar como **assistente completo no próprio computador**, com microfone e alto-falantes locais, ou integrar um dispositivo **ESP32-S3**. Home Assistant é opcional em ambos os modos.

O firmware complementar roda no ESP32-S3 e cuida da palavra de ativação, do microfone, da tela e do alto-falante. [Juvenal ESP32-S3 (`juvenal_esp_v2`)](https://github.com/antonio-abrantes/juvenal_esp_v2)

## Painel do servidor

<table>
  <tr>
    <td width="50%"><a href="docs/screenshots/ao-vivo.png"><img src="docs/screenshots/ao-vivo.png" width="480" alt="Ao Vivo com conversa, volume, ganho e medidor do microfone do ESP32" /></a><br /><strong>Ao Vivo</strong></td>
    <td width="50%"><a href="docs/screenshots/automacoes.png"><img src="docs/screenshots/automacoes.png" width="480" alt="Automações com expressões, envio de avisos e catálogo do Home Assistant" /></a><br /><strong>Automações</strong></td>
  </tr>
  <tr>
    <td width="50%"><a href="docs/screenshots/ias-e-modelos.png"><img src="docs/screenshots/ias-e-modelos.png" width="480" alt="IAs e modelos com provedor ativo, perfis salvos e testes de capacidade" /></a><br /><strong>IAs e modelos</strong></td>
    <td width="50%"><a href="docs/screenshots/memoria.png"><img src="docs/screenshots/memoria.png" width="480" alt="Memória com associações do Home Assistant sugeridas e aprovadas" /></a><br /><strong>Memória</strong></td>
  </tr>
</table>

Capturas do painel com dados demonstrativos. Clique em uma imagem para ampliar.

## Estado do projeto

O painel reúne conversa e áudio ao vivo, automações, personalidade, perfis de IA, memória de ações, lembretes, configurações e diagnóstico. O volume do ESP32 pode ser ajustado com um firmware que já ofereça a API de volume. O ganho ajustável e a restauração do padrão exigem o firmware atualizado. A compilação, a gravação e a validação na placa dessa revisão de áudio ficam para uma etapa posterior.

**Etapa Home Assistant e persona concluída em 14/11/2026**, por aceite do usuário após informar que a integração passou a funcionar. A entrega inclui dois modos HA, comandos sem cadastro obrigatório, logs de POST e persona breve com interpretação de transcrição imperfeita. O aceite não comprova individualmente todos os modos e cenários de falha; as verificações complementares ficam no [guia HA](docs/home-assistant.md).

O núcleo de conversa e a entrada ESP por WebSocket já têm evidências de STT/IA, playback e continuidade. LEDs de inicialização e boca por amplitude foram aprovados no hardware. Em 15/11/2026, o usuário também demonstrou execução nativa com systemd no Orange Pi e resposta ao ESP usando Parakeet PT-BR; verificações prolongadas de robustez continuam separadas desse aceite funcional.

O firmware experimental **Juvenal Visual v0.4**, em juvenal_http_teste, permanece WAV/HTTP POST. O cliente integrado está no principal juvenal_esp, com ESP-IDF **5.4.4**, face, painel e diagnóstico WAV preservados. A integração HA é executada no servidor e não exige nova alteração de firmware.

## Como a conversa funciona

A entrada pode vir do microfone do próprio computador ou do ESP por WS. Na instalação atual do autor, LOCAL_VOICE_ENABLED=false: wake e microfone ficam no ESP; o Python recebe PCM, executa o ASR selecionado (Whisper ou Parakeet), consulta a IA e entrega no destino configurado. Para operar somente no computador, use o modo descrito abaixo.

As integrações têm responsabilidades distintas:

| Configuração | Finalidade |
|---|---|
| `LLM_PROVIDER` e variáveis do provedor | Gerar a resposta da IA; suporta OpenAI, Ollama, Groq, servidor compatível e webhook conversacional |
| `WEBHOOK_URL` / `WEBHOOK_API_KEY` | Provedor alternativo, ativo somente com `LLM_PROVIDER=webhook`; contrato `message` → `response` |
| `AUDIO_TEXT_ENDPOINT_URL` | Receber a resposta final já produzida; ativo com `AUDIO_OUTPUT_MODE=endpoint` |
| Ferramenta Home Assistant | Encaminhar comandos residenciais à IA do HA com configuração `HASS_*`; catálogo opcional, API com fala no ESP ou endpoint com fala remota |

Com OpenAI como provedor e saída `endpoint`, a resposta é gerada pela OpenAI e depois enviada ao webhook. O corpo devolvido por esse webhook pode ser registrado para diagnóstico; não é interpretado como nova resposta da IA, ferramenta ou áudio.

## Modos de saída

| `AUDIO_OUTPUT_MODE` | Comportamento |
|---|---|
| `local` | Sintetiza com Piper e reproduz no dispositivo de áudio do servidor |
| `endpoint` | Entrega a resposta comum por POST; ações HA seguem a política de áudio específica abaixo |
| `esp32` | Piper → PCM16 mono 16 kHz → WS v1; conclui após confirmação do TX pelo ESP. Exige cliente com playback habilitado e montagem apta |

No modo `endpoint`, o formato padrão é JSON `{"texto": "resposta final da IA"}`; há opção de texto puro. Status aceito confirma entrega HTTP conforme a configuração, sem confirmar reprodução de fala. Não há reenvio ou mudança automática de destino após falha.

`LOCAL_VOICE_ENABLED` controla wake/microfone do host, `STT_ENABLED` habilita a transcrição com o backend selecionado e `AUDIO_OUTPUT_DEVICE` escolhe somente a reprodução local. No modo endpoint, o aceite HTTP conclui a entrega do turno, sem presumir que um receptor externo terminou de falar. Na extensão WS v1, o ESP pode retomar a escuta na mesma conexão após essa entrega.

### Botão opcional do ESP32

Um ESP32 com botão pode abrir uma conversa com uma saudação curta. O servidor sintetiza a frase com o TTS configurado e aguarda a confirmação do playback PCM antes de abrir a escuta. A saudação não usa o LLM. Durante a conversa, o botão pode encerrar a escuta ou pedir que o servidor aguarde o fim do turno ativo antes de fechar a sessão.

O modo por palavra de ativação continua disponível em montagens sem botão ou LED RGB externo, com as configurações atuais de voz. O fluxo de saudação, escuta e encerramento pelo botão foi validado no servidor local de desenvolvimento no Windows. [Contrato WebSocket](docs/esp32-websocket-mic.md#botão-opcional-do-esp32)

## Instalação e execução

Use **Python 3.11** como referência. Há execução manual comprovada no Windows e execução nativa com systemd no Orange Pi 3B/Debian 12 ARM64. A compatibilidade e o desempenho em outros hosts precisam de avaliação própria.

Execute os comandos a partir da raiz deste repositório. Em instalação nova, prepare a configuração e um prompt local sem substituir arquivos existentes.

Windows / PowerShell:

~~~powershell
if (-not (Test-Path .env)) { Copy-Item .env.example .env }
if (-not (Test-Path configs/system_prompt.md)) {
    Copy-Item configs/system_prompt.example.md configs/system_prompt.md
}
~~~

Linux:

~~~bash
[ -f .env ] || (umask 077; cp .env.example .env)
[ -f configs/system_prompt.md ] || (umask 077; cp configs/system_prompt.example.md configs/system_prompt.md)
~~~

Edite o `.env` local com seu provedor, credenciais e capacidades. Para um diagnóstico com microfone local e entrega de texto:

~~~dotenv
LLM_PROVIDER=openai
OPENAI_API_KEY=
OPENAI_MODEL=
AUDIO_OUTPUT_MODE=endpoint
LOCAL_VOICE_ENABLED=true
STT_ENABLED=true
AUDIO_TEXT_ENDPOINT_URL=
AUDIO_TEXT_ENDPOINT_FORMAT=json
AUDIO_TEXT_ENDPOINT_SUCCESS_STATUSES=200,201,202
AUDIO_TEXT_ENDPOINT_TIMEOUT_SECONDS=10
~~~

Preencha os campos vazios com sua chave, modelo disponível e URL do receptor; escolha os dispositivos locais conforme o host. A URL de saída não é a URL do provedor de IA. Autenticação do webhook é configurada separadamente, apenas quando exigida pelo receptor.

Para entrada por wake word, copie o modelo personalizado validado `juvehnal.tflite` para `models/`, conforme [modelos](models/README.md). Pesos não são distribuídos neste repositório. Entrada exclusivamente textual dispensa esse modelo e exige `LOCAL_VOICE_ENABLED=false`, `STT_ENABLED=false`.

Depois da configuração, instale e inicie manualmente:

~~~powershell
.\scripts\install.ps1
.\scripts\start.ps1
~~~

~~~bash
bash scripts/install.sh
bash scripts/start.sh
~~~

O instalador preserva o `.env` existente e não inicia a aplicação ou outros serviços. O perfil `auto` escolhe dependências conforme a configuração; perfis explícitos `text`, `endpoint`, `local` e `esp32` escolhem pacotes e não alteram o `.env`. O perfil `endpoint` é para áudio recebido sem captura local; para wake/microfone no host, use `auto` com as opções acima.

Whisper, Parakeet e Piper podem baixar modelos ao iniciar a capacidade correspondente. A saída endpoint comum dispensa Piper; a API HA com resposta no ESP precisa dele, mesmo quando a saída geral é endpoint. Detalhes: [configuração](docs/configuration.md) e [preparação Linux](docs/homelab-linux-setup.md).

## Usar somente no Windows, sem ESP32

O Juvenal também funciona como uma aplicação de voz independente no próprio Windows: **microfone do computador → wake word “Juvenal” → transcrição → IA → Piper → alto-falantes ou fones do computador**. O Python detecta a palavra de ativação, captura a pergunta e reproduz a resposta; não é necessário conectar um ESP32 ou instalar Home Assistant. O painel é acessado no próprio PC em [http://127.0.0.1:8000](http://127.0.0.1:8000).

No `.env` privado desse computador, configure:

~~~dotenv
LOCAL_VOICE_ENABLED=true
STT_ENABLED=true
AUDIO_OUTPUT_MODE=local
ASR_BACKEND=parakeet
TTS_BACKEND=piper
PIPER_MODEL=pt_BR-faber-medium
WAKE_WORD_MODEL=models/juvehnal.tflite
AUDIO_INPUT_DEVICE=
AUDIO_OUTPUT_DEVICE=
~~~

`ASR_BACKEND=whisper` também é suportado; nesse caso, continuam valendo as opções `WHISPER_*`. Manter as variáveis de dispositivo vazias usa a seleção padrão do sistema, com as tentativas de compatibilidade locais existentes. Para escolher explicitamente, informe o índice numérico do dispositivo em cada variável. Habilite o acesso ao microfone nas permissões do Windows para aplicativos de área de trabalho.

Disponibilize o modelo personalizado de wake word `juvehnal.tflite` no caminho configurado; ele não acompanha o clone. É o mesmo artefato de reconhecimento já utilizado pelo projeto, mas a detecção passa a acontecer no computador. Os modelos ASR e Piper são carregados pelas respectivas bibliotecas e podem ser baixados na primeira inicialização.

Comandos no PowerShell, **a partir da raiz deste repositório** (`projects/juvenal_server` no workspace):

~~~powershell
.\scripts\install.ps1 -DependencyProfile local
.\scripts\start.ps1
~~~

O perfil `local` instala as capacidades de microfone/wake word, o ASR selecionado e o Piper/player local. Ele preserva o `.env` existente e não escolhe o modo por você: salve a configuração acima antes de instalar/iniciar. O script usa a venv do servidor, sem exigir ativação manual. Na inicialização, confira `saída=local entrada_local=True stt=True`, a ausência de avisos de indisponibilidade do motor de voz e a ativação da wake word; depois diga “Juvenal” e aguarde a escuta para fazer a pergunta. O indicador `tts` em `/health` ajuda a conferir a carga do motor, enquanto o teste de voz confirma os dispositivos de áudio reais.

A configuração de IA continua sendo `LLM_PROVIDER` e suas variáveis existentes. O processamento no computador não torna uma API remota offline: provedores externos precisam de internet; Ollama é uma opção de provedor local, se instalado/configurado separadamente. A integração Home Assistant permanece opcional (`HASS_ENABLED=false` a desativa); no modo HA `text_endpoint`, a fala dessa ação continua sendo responsabilidade do receptor externo, conforme seu contrato.

Para retornar ao uso pelo ESP, selecione `LOCAL_VOICE_ENABLED=false` e `AUDIO_OUTPUT_MODE=esp32` no `.env` da instalação correspondente e reinicie o Python. A troca entre esses modos não requer alterar o firmware já compatível. A imagem Docker publicada continua destinada ao perfil headless do ESP; os comandos desta seção são para execução nativa no Windows.

## Transcrição: Whisper ou Parakeet PT-BR

Os dois backends podem permanecer instalados; apenas o selecionado é carregado na memória. A ausência de `ASR_BACKEND` mantém `whisper` como padrão de compatibilidade. Na instalação do autor, o escolhido para uso atual é **Parakeet PT-BR ONNX/INT8**:

~~~dotenv
ASR_BACKEND=parakeet
PARAKEET_MODEL=alefiury/parakeet-tdt-v3-ptBR-30s-onnx
~~~

Para uma instalação existente, acrescente a dependência opcional usando o Python da venv do servidor:

~~~powershell
.\.venv\Scripts\python.exe -m pip install -r requirements-asr-parakeet.txt
~~~

~~~bash
.venv/bin/python -m pip install -r requirements-asr-parakeet.txt
~~~

Reinicie o Python após editar o `.env`; na instalação nativa com a unit fornecida, use `sudo systemctl restart juvenal-server.service`. Para voltar, selecione `ASR_BACKEND=whisper`, mantendo as opções `WHISPER_*`. A troca não exige alteração no ESP. No Windows, `start.ps1 -AsrBackend parakeet` permite escolha temporária; sem esse parâmetro, vale o `.env`. A imagem Docker atual inclui somente Whisper; a dependência opcional descrita aqui foi avaliada na execução nativa.

**Resultado observado pelo autor em 15/11/2026:** no Orange Pi 3B, RK3566 até 1,8 GHz, 8 GB de RAM, Debian 12 ARM64/Python 3.11, o Parakeet apresentou reconhecimento percebido como bem melhor e menor tempo de transcrição que o **faster-whisper base, CPU/INT8**, usado inicialmente. Nos logs, o Whisper anterior levou **4,34–5,43 s**; oito transcrições com texto do Parakeet levaram **1,72–2,99 s**, com média de **2,36 s**. As oito respostas tiveram playback confirmado pelo ESP. A primeira captura do Parakeet retornou texto vazio e o servidor retomou a escuta.

São observações de uso com gravações diferentes, não um benchmark controlado nem garantia para outros equipamentos. Os cerca de **664 MB** vistos no download são do checkpoint Parakeet INT8, não uma medição de RAM nem o tamanho do Whisper anterior. Permanecem limitações de reconhecimento, como nomes próprios; a comparação com os mesmos WAVs está no [roteiro de ASR](docs/comparacao-asr.md). Créditos e licença do checkpoint: [alefiury/parakeet-tdt-v3-ptBR-30s-onnx](https://huggingface.co/alefiury/parakeet-tdt-v3-ptBR-30s-onnx); runtime [onnx-asr](https://github.com/istupakov/onnx-asr).

## Docker, GHCR e Portainer

O empacotamento Docker está preparado para **linux/arm64** e **linux/amd64**, com Whisper/Piper na CPU, usuário sem root e volumes para configuração, dados e modelos. A imagem é headless: wake/microfone e alto-falante continuam no ESP.

Os workflows publicam no GHCR **somente no push de tags**: vX.Y.Z-dev/beta/rc.N para o canal dev; vX.Y.Z para produção (prod/latest). Push em develop/main ou PR não dispara build. A tag constrói o commit apontado, independentemente da branch; nenhuma implantação é automática.

Use os exemplos [Docker Compose](docker/compose.yml) ou [Swarm/Traefik](docker/stack.swarm.yml), colando o YAML no Portainer e importando o .env em Environment variables. Credenciais e persona pessoal não entram na imagem. A primeira publicação e execução nas duas arquiteturas ainda precisam de conferência manual.

Veja [publicação, volumes, persona, Portainer e ajustes WSS do ESP](docker/README.md).

## Alteração do destino

Para enviar a resposta ao webhook, use `AUDIO_OUTPUT_MODE=endpoint` e preencha `AUDIO_TEXT_ENDPOINT_*`. Para ouvir pelo computador, use `AUDIO_OUTPUT_MODE=local`, configure Piper/dispositivo e instale as dependências locais correspondentes. Reinicie o processo após mudar o `.env`.

Para retornar áudio ao ESP, com a montagem já validada (GPIO15/16/17, USB5V/GND comum), use o speaker habilitado no header privado do firmware, defina `AUDIO_OUTPUT_MODE=esp32`, `TTS_BACKEND=piper`, configure `PIPER_MODEL` e instale o perfil `esp32` (ASR selecionado + Piper, sem player do host). Reinicie o servidor; a integração inicial exige firmware compatível já gravado, enquanto trocar somente o backend ASR dispensa novo flash. Origem textual/microfone do host sem vínculo WS não consegue receber essa saída e retorna indisponibilidade; não existe fallback. Para voltar ao webhook, restaure `AUDIO_OUTPUT_MODE=endpoint` e reinicie; não precisa habilitar speaker no ESP.

## Painel, configuração e privacidade

O servidor atende na porta `8000` por padrão. Configure `PANEL_USERNAME` e `PANEL_PASSWORD` no `.env` para acessar os controles administrativos. O WebSocket do painel fica em `/ws` e aceita entrada textual pelo evento `send_text`. A rota `/health` informa as capacidades disponíveis.

| Tela | Função |
|---|---|
| **Ao Vivo** (`/`) | Acompanha a conversa e exibe volume, ganho e nível do microfone do ESP32 durante a captura WebSocket. |
| **Automações** (`/automacoes`) | Seleciona expressões, envia avisos falados ao ESP32, acompanha a entrega e administra o catálogo do Home Assistant. |
| **Personalidade** (`/personalidade`) | Edita o estilo da conversa e permite revisar os fatos cadastrados pelo painel ou por voz. [Guia de personalidade e conhecimento](docs/personalidade-e-conhecimento.md) |
| **IAs e modelos** (`/ias-e-modelos`) | Salva perfis de provedor e modelo, verifica resposta textual e suporte a ferramentas e aplica o perfil na próxima sessão. **Restaurar padrão** retoma o provedor configurado no `.env`. |
| **Memória** (`/memoria`) | Sugere associações após três execuções distintas, confirmadas pela API direta do Home Assistant para a mesma ação e entidade. As associações aprovadas ajudam a interpretar pedidos futuros. |
| **Lembretes** (`/lembretes`) | Cria, lista, edita e exclui lembretes pontuais e mostra o estado da entrega. |
| **Configurações** (`/configuracoes`) | Mostra capacidades, valores efetivos e suas origens. Permite ajustar localidade e fuso e definir a retenção dos diagnósticos. |
| **Diagnóstico** (`/diagnostico`) | Permite filtrar os registros por período, origem, nível e texto. |

### Guardar fatos por voz e usar lembretes

| O que fazer | Exemplo e resultado |
|---|---|
| Guardar um fato | Diga “Lembra que o aniversário da Ana Paula é dia 10 de fevereiro”. O fato aparece em **Personalidade → Conhecimento** e pode ser consultado depois com “Quando é o aniversário da Ana Paula?”. |
| Agendar um aviso | Diga “Me lembra daqui a dois minutos de desligar o forno” ou “Anota dentista amanhã às nove”. O Juvenal agenda o aviso usando o fuso configurado em **Configurações**. |
| Consultar a agenda | Pergunte “Tenho alguma coisa pendente?”, “O que tenho pra hoje?” ou “O que estava agendado ontem?”. Depois de consultar um dia, você pode perguntar “E amanhã?” na mesma conversa. |
| Excluir um aviso | Diga “Exclua o lembrete de desligar o forno”. O Juvenal identifica o lembrete e pergunta se você confirma. Responda “sim” na mesma conversa em até 60 segundos. Pelo painel, use **Excluir** e confirme na interface. |

Você também pode consultar por assunto com “Tem algum lembrete sobre o dentista?” ou por situação com “Quais lembretes de hoje já foram entregues?”. As datas seguem o fuso de **Configurações** e se referem ao horário agendado. Se houver mais resultados do que cabem na resposta, o Juvenal informa quantos faltam. Pergunte “Quais são os outros?” para continuar. No painel **Lembretes**, você pode criar avisos, editar os agendados e acompanhar a entrega.

Os avisos usam a saída de áudio já configurada. A agenda local é criada automaticamente em `JUVENAL_DATA_DIR/reminders.sqlite3` e mantém os lembretes entre reinícios.

**Estas funções não acrescentam variáveis de ambiente.** Se a instalação já atende às condições abaixo, basta atualizar o código no servidor e reiniciar o serviço.

- **Painel.** Use as credenciais existentes de `PANEL_USERNAME` e `PANEL_PASSWORD`. Os lembretes criados pelo painel funcionam com a saída configurada mesmo quando as ferramentas do modelo estão desativadas.
- **Pedidos por voz.** Use `TOOLS_ENABLED=true` e um modelo com suporte confirmado a ferramentas. Para um perfil salvo, habilite ferramentas e use **Testar ferramentas** em **IAs e modelos**. Para o provedor padrão do `.env`, mantenha `LLM_TOOL_CALLING_CONFIRMED=true` e preencha `LLM_TOOL_CALLING_PROVIDER` e `LLM_TOOL_CALLING_MODEL` com o provedor e o modelo efetivos.
- **Entrega no ESP32.** Com `AUDIO_OUTPUT_MODE=esp32`, o servidor usa as notificações proativas existentes. É preciso ter `EVENTS_ENABLED=true`, `EVENTS_API_KEY` preenchida e `ESP_DEVICE_TOKEN` configurado no servidor e na placa. O ESP32 precisa estar conectado e aceitar avisos falados. Uma instalação que já reproduz avisos pela tela **Automações** usa a mesma configuração.

### Opções do `.env`

| Variável | Uso |
|---|---|
| `PANEL_USERNAME`, `PANEL_PASSWORD` | Credenciais do painel do servidor. |
| `ESP_AUDIO_DEVICE_IP`, `ESP_AUDIO_USERNAME`, `ESP_AUDIO_PASSWORD` | IPv4 privado do ESP32 e credenciais do painel local da placa. O servidor precisa alcançar o ESP32 na porta `80`. [Guia de áudio do ESP32](docs/esp32-websocket-mic.md#áudio-no-ao-vivo) |
| `JUVENAL_TIMEZONE`, `WEATHER_DEFAULT_LOCATION` | Fuso IANA e localidade de base, por exemplo `America/Sao_Paulo` e `Sousa, PB, Brasil`. A tela **Configurações** permite sobrescrever esses valores e restaurar o padrão. |
| `VOICE_OPENING_FILTER_ENABLED` | `true` por padrão. Na abertura por voz, descarta eco isolado da palavra de ativação e marcadores de ruído. Perguntas e falas curtas seguem para a conversa. |
| `CONVERSATION_IDLE_TIMEOUT_SECONDS` | Tempo de espera por nova fala durante a conversa com o ESP32. |
| `LLM_PROFILES_REQUIRE_HTTPS` | `false` por padrão, com administração por HTTP ou HTTPS. Use `true` para exigir HTTPS nos perfis. |
| `LLM_PROFILE_ALLOWED_ENDPOINTS` | Acrescenta destinos que podem ser selecionados nos perfis de IA. O `.env.example` mostra a sintaxe. |
| `EVENTS_ENABLED`, `EVENTS_API_KEY` | Habilitam a fila de eventos que atende avisos e expressões. `EVENTS_ACTIONS_ENABLED` habilita separadamente o recebimento de comandos por webhook. |
| `DIAGNOSTICS_RETENTION_DAYS` | Retenção inicial dos registros técnicos. O ajuste salvo em **Configurações** tem prioridade. |
| `JUVENAL_DATA_DIR` | Pasta que armazena preferências, perfis, memória, lembretes, eventos e diagnósticos. O padrão é `data/`. |

### Arquivos e dados locais

- O prompt base vem de `configs/system_prompt.md`, criado a partir do [exemplo](configs/system_prompt.example.md). Alterações feitas em **Personalidade** ficam no arquivo de perfil dentro de `JUVENAL_DATA_DIR`.
- `LOG_TRANSCRIPTS=true` exibe texto reconhecido; `AUDIO_TEXT_ENDPOINT_LOG_RESPONSE=true` exibe uma prévia de até 4096 bytes do retorno HTTP. Ambas ficam desabilitadas no exemplo e devem ser habilitadas deliberadamente: os logs podem conter conversa privada.
- `.env`, prompts pessoais, ambientes virtuais, modelos, gravações, logs, dados e arquivos históricos ficam excluídos pelo `.gitignore`. Somente exemplos revisados devem ser versionados. Não force a inclusão de arquivos ignorados.

Consulte a [estrutura dos módulos](PROJECT_STRUCTURE.md), o [contrato WS v1 e migração](docs/esp32-websocket-mic.md) e a [operação Linux/systemd](docs/homelab-linux-setup.md). Os guias de ASR/wake word preservam referências históricas.

## Modelo personalizado e agradecimentos

O modelo que reconhece a palavra **“Juvenal”**, identificado nos arquivos como `juvehnal`, foi treinado com os recursos do projeto **[TaterTotterson/Tater-Wake-Words](https://github.com/TaterTotterson/Tater-Wake-Words)**. Agradecemos ao autor pela disponibilização do projeto e dos recursos para criação de wake words personalizadas.

Esse modelo reconhece a palavra de ativação. A transcrição da fala seguinte é responsabilidade do backend ASR selecionado (Whisper ou Parakeet); a resposta conversacional vem do provedor configurado. O treinamento não é executado pelo Juvenal Server. Preserve os avisos e licenças aplicáveis aos modelos e componentes utilizados.

## Home Assistant

A integração é opcional e roda no Python: Juvenal encaminha o comando residencial à IA do Home Assistant, que interpreta e executa. **Não é necessário cadastrar ações** no padrão HASS_REQUIRE_CATALOG=false. Pedidos claros seguem diretamente; dúvidas relevantes da transcrição são esclarecidas antes do envio.

| HASS_MODE | Execução e resposta |
|---|---|
| api - padrão | POST em /api/conversation/process com Bearer e agente configurável. O speech retornado é sintetizado no servidor e reproduzido no ESP de origem ou no computador, conforme o modo local. Sem reescrita por outro LLM |
| text_endpoint | Envia comando ao receptor configurado, que executa e fala remotamente. Essa ação não produz TTS no ESP, mesmo com AUDIO_OUTPUT_MODE=esp32 |

HASS_ENABLED liga/desliga o módulo; HASS_API_ENDPOINT, HASS_API_TOKEN e HASS_AGENT_ID configuram a API. No modo alternativo, use HASS_TEXT_ENDPOINT_URL e o campo JSON HASS_TEXT_ENDPOINT_FIELD. Os dados ficam no .env privado do servidor; alterar modo exige apenas reiniciar Python, sem regravar o ESP. HASS_* é independente de AUDIO_TEXT_ENDPOINT_URL, que entrega respostas comuns.

TOOLS_ENABLED e a configuração estruturada do provedor/modelo precisam estar habilitados. Logs mostram início, HTTP, duração e resultado do POST; HASS_LOG_CONTENT acrescenta conteúdo limitado e sanitizado. Não há reenvio automático de ações com resultado incerto.

Na tela **Automações**, o catálogo pode ser editado com as credenciais do painel. `HASS_REQUIRE_CATALOG=true` faz a execução exigir uma ação cadastrada e autorizada. O catálogo fica em `JUVENAL_DATA_DIR/automacoes.md`. [Configuração do Home Assistant](docs/home-assistant.md)

A persona personalizável prioriza respostas curtas, recusa textos deliberadamente longos e interpreta erros claros de transcrição pelo contexto. Quando faltar clareza, faz uma pergunta breve. Consulte [personalização](docs/configuration.md#personalizar-a-persona).

## Consultas à internet

O módulo opcional oferece **clima e temperatura pela Open-Meteo**, **câmbio PTAX pelo Banco Central** e **pesquisa de notícias e eventos pelo DuckDuckGo** via biblioteca Python DDGS. O servidor usa o provedor de IA e o destino de resposta que já estiverem configurados.

Instale as dependências de `requirements-internet.txt`, preencha o `.env` do servidor e reinicie o processo.

```dotenv
INTERNET_ENABLED=true
WEB_SEARCH_ENABLED=true
WEB_SEARCH_PROVIDER=duckduckgo
WEATHER_DEFAULT_LOCATION=Sousa, Paraíba
```

`INTERNET_ENABLED` ativa o módulo e `WEB_SEARCH_ENABLED` habilita a pesquisa. A localidade é a referência para consultas de clima que chegam sem uma cidade explícita. Use sua cidade ou ajuste o valor em **Configurações → Localização e fuso**.

O painel Python mostra as fontes; o ESP recebe a resposta em voz pelo WS existente. PTAX é referência datada, não preço de negociação ao vivo. **A busca roda no Python: não precisa de container, serviço auxiliar nem chave de API. No Orange Pi, manter execução nativa/systemd e nunca subir containers do Juvenal ou auxiliares.** Implementação entregue, ainda sem validação funcional desta etapa. Veja [configuração, instalação, comandos e verificações manuais](docs/internet.md).

## Validação em hardware

O ESP principal já forneceu áudio e recebeu respostas em sessões reais; a continuidade também foi informada como funcionando. No ambiente atual, entrada vem do ESP e AUDIO_OUTPUT_MODE=esp32; LOCAL_VOICE_ENABLED=false desliga somente o microfone do computador. ESP_DEVICE_ID/ESP_DEVICE_TOKEN devem corresponder nos dois projetos. Não exponha token em URL. O experimental WAV permanece separado. A etapa Home Assistant/persona foi encerrada por aceite do usuário; os cenários complementares estão separados no [guia dos dois modos](docs/home-assistant.md).

Não foram individualmente comprovados o modo HA alternativo, alternância/desativação e todos os erros; esses cenários continuam como verificações complementares. Volume/persistência nas condições não relatadas, limites/cancelamento, recuperação prolongada e início após reboot do host continuam pendências próprias. A execução nativa Linux/systemd com Parakeet foi observada no Orange Pi em 15/11; isso não comprova todos os cenários operacionais. Os recebimentos HTTP 200 anteriores e os playback confirmados no ESP continuam evidências das integrações correspondentes.

A validação funcional é manual, pelo usuário. Não há suíte automatizada de testes ou implantação automática nesta entrega.

## Continuidade da conversa com o ESP

Na extensão v1 de14/11/2026, uma wake inicia conversa de vários turnos no mesmo WS. Configure no .env do Python:

~~~dotenv
CONVERSATION_IDLE_TIMEOUT_SECONDS=10
~~~

O ESP informa quando está pronto para escutar e quando a fala começa. O prazo conta somente na escuta ociosa, é cancelado na fala e reiniciado depois da resposta completa e de nova prontidão. Captura de fala, STT, ferramentas, TTS e espera do ACK não consomem esse prazo. Expiração encerra o WS ordenadamente e devolve o ESP à wake.

É necessária uma atualização inicial coordenada dos dois projetos para os novos eventos. Depois dela, alterar10 para20 nessa variável e reiniciar o Python é suficiente, mantendo o firmware instalado. As antigas ESP_CONTINUATION_SECONDS/ESP_FIRST_SPEECH_SECONDS não controlam mais o v1; não há timeout ocioso duplicado no ESP. Veja o [contrato e a configuração](docs/esp32-websocket-mic.md).

O usuário informou que a continuidade passou a funcionar após a atualização dos dois projetos. A alteração 10 para 20 s também teve conferência específica isolada do servidor. LEDs e boca foram aprovados no hardware, e o usuário posteriormente informou funcionamento da integração Home Assistant. O encerramento da etapa preserva as verificações específicas ainda não relatadas.
