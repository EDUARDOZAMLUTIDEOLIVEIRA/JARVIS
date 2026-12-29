# Ficha Técnica de Engenharia — Projeto J.A.R.V.I.S.

> **Versão atual:** `PC Agent v0.7.2` · Protocolo `v1.0` · **Repositório:** `EDUARDOZAMLUTIDEOLIVEIRA/JARVIS` (privado, commit `6bec98d`, 101 arquivos) · **Testes:** `47/47 passed` (0 warnings)

---

## 1. Topologia de Hardware e Restrição de Projeto

| Papel | Hardware | SO | Carga de Trabalho Permitida |
|---|---|---|---|
| **Notebook (Host Principal)** | Intel Core i5 10ª gen (4C/8T) · **8 GB RAM** · SSD | Windows 11 | 100% da IA, voz (STT/TTS), cérebro, memória, pesquisa web, orquestração, servidor WebSocket/HTTP e UI |
| **PC Principal (Executor — `PC-Edu`)** | AMD Ryzen 7 5700G · **NVIDIA RTX 5060 8 GB** · 16 GB RAM | Windows 11 | **Zero IA, zero GPU, zero portas abertas.** Apenas um agente leve (~21 MB `.exe`, ~20–35 MB RAM ocioso) que abre conexão de saída ao Host |

```mermaid
flowchart LR
    subgraph NB["Notebook (Host - i5 10a gen, 8 GB RAM)"]
        UI["HUD Web (HTML/CSS/JS puro)\nGaveta lateral + Audio Viz"]
        API["FastAPI + Routers REST\n+ WS /ws/ui + WS /ws/agent"]
        VOICE["Voz Hibrida\nVosk small PT-BR (wake word)\n+ faster-whisper base int8\n+ Piper TTS (faber-medium)"]
        BRAIN["Cerebro\nFast Router (regex PT-BR)\n+ llama-server.exe (Qwen2.5-1.5B Q4_K_M)\n+ ReAct max 3 passos"]
        MEM["SQLite (WAL + FTS5)\nMemoria seletiva + Lembretes\n+ Historico com poda"]
        WEB["Pesquisa Web\nddgs + BS4 + httpx\n(Playwright lazy)"]
        SPOT["Spotify Web API\n(spotipy Premium)"]
        UI <-->|WS/HTTP localhost| API
        VOICE <--> BRAIN
        BRAIN <--> MEM
        BRAIN <--> WEB
        BRAIN <--> SPOT
        BRAIN <--> API
    end

    subgraph PC["PC Principal (Executor - ZERO IA / ZERO GPU)"]
        AGENT["JARVIS-PCAgent.exe v0.7.2\n(PyInstaller --onefile, 21.1 MB)\nCliente WS persistente"]
        ACT["ActionRegistry\n33 acoes em allowlist\n(pywin32, psutil, ctypes, sounddevice)"]
        AGENT --> ACT
    end

    AGENT -- "WS/WSS de saida (LAN)\nAuth mutua HMAC-SHA256 + RTT" --> API
```

---

## 2. Orçamento Real de Memória no Host (8 GB RAM)

| Componente | Estado | RAM Estimada | Observação |
|---|---|---|---|
| Windows 11 | Base | ~3.0–3.6 GB | — |
| Host Python (`FastAPI` + `uvicorn` + `SQLite`) | Sempre ativo | ~70–120 MB | Loop assíncrono + reaper de ociosidade |
| Vosk (`vosk-model-small-pt-0.3`, 30.9 MB em disco) | Sempre ativo | ~80–130 MB | Só escuta passiva + wake word |
| `faster-whisper base` (`int8`, CPU) | Sob demanda | ~250–400 MB | Transcrição final do comando PT-BR |
| Piper TTS (`pt_BR-faber-medium.onnx`, 60.3 MB) | Sob demanda | ~60–150 MB | Voz masculina neural offline |
| `llama-server.exe` (`qwen2.5-1.5b-instruct-q4_k_m.gguf`, 1.06 GB) | *Lazy* + unload automático | ~1.1–1.4 GB | Descarrega após `idle_unload_seconds=300` |
| UI (Edge/Chrome) | Sob demanda | ~150–300 MB | Sem framework JS, sem build Node |
| **Total pior cenário (sem Playwright)** | — | **~4.7–6.0 GB** | Cabe em 8 GB com folga moderada |

> **Descoberta crítica de CPU:** a wheel `llama-cpp-python` crashava com **`0xc000001d` (`ILLEGAL_INSTRUCTION`)** no i5 10ª geração (incompatibilidade de SIMD). Resolvido usando o binário oficial **`llama-server.exe` (`ggml-org/llama.cpp b13696`)** como subprocesso — dispatch automático de CPU e devolução real de 100% da RAM ao matar o processo no unload.

---

## 3. Protocolo de Comunicação e Segurança

- **Transporte:** WebSocket bidirecional persistente (`/ws/agent`), conexão iniciada **exclusivamente** pelo PC Principal (`ws://` ou `wss://` TLS opcional).
- **Autenticação mútua HMAC-SHA256 (`shared/security.py`):** o token compartilhado de 256 bits **nunca trafega pela rede**.
  1. Host valida IP de origem (apenas RFC1918/LAN/loopback).
  2. Host envia `auth.challenge` com `nonce` de 256 bits (`secrets.token_hex(32)`).
  3. Agent responde `HMAC-SHA256(token, "client:{agent_id}:{nonce}:{ts}:{version}")`.
  4. Host valida `agent_id` na allowlist, janela anti-replay (`±60s`) e assinatura em tempo constante (`hmac.compare_digest`).
  5. Host responde `auth.ok` com assinatura do servidor (`"server:..."`); Agent valida para impedir spoofing do Host.
- **Resiliência:** heartbeat bidirecional (`ping`/`pong`) com medição real de RTT, detecção de sessão *stale*, substituição segura de sessão duplicada, e *exponential backoff* com *jitter* (`1s → 30s`, ±20%).
- **Proteções de API e execução:**
  - API REST do Host restrita a `localhost` + validação CSRF de `Origin` + header `X-Jarvis-UI: 1` para leitura de token.
  - Allowlist estrita no `pc_agent`: **nenhum** shell/CMD/PowerShell/script arbitrário é permitido.
  - Bloqueio explícito em `app.open_any`: `cmd`, `powershell`, `pwsh`, `regedit`, `diskpart`, `format`, `wscript`, `cscript`, `mshta`, `taskkill`, `rundll32`, `shutdown`.
  - Proteção contra *path traversal* em `file.search` / `file.info`.
  - Sanitização contra *prompt injection* em páginas web (`<DADOS_EXTERNOS_NAO_CONFIAVEIS>`).
  - Aprovação humana obrigatória (`CONFIRMATION_REQUIRED`) para desligar/reiniciar/suspender, fechar apps protegidos e enviar mensagens no WhatsApp — respondível **por voz ou modal**.

---

## 4. Pipeline de Voz e Áudio (`host/voice/`)

- **Wake word (`stt.py`):** `vosk-model-small-pt-0.3` contínuo com ~35 aliases fonéticos + fuzzy (`SequenceMatcher >= 0.66`) e `clean_stt_transcript()` (deduplicação de gagueiras).
- **Transcrição de comando (`whisper_stt.py`):** híbrido — Vosk dispara a ativação e `faster-whisper base int8` (CPU) transcreve o PCM capturado (com *pre-roll* ring buffer de 8 chunks / ~2s para não cortar a primeira palavra).
- **Síntese (`tts.py`):** Piper TTS offline (`pt_BR-faber-medium`), velocidade e volume configuráveis.
- **Roteamento de áudio configurável:** microfone no Notebook, saída selecionável entre **alto-falantes do Notebook** ou **headset do PC Principal** (chunks WAV streaming via WebSocket existente; `sounddevice` + `numpy` no agente).
- **Aprovação por voz sem wake word (`manager.py`):** quando `approvals.list_pending()` não está vazio, o microfone entra em modo resposta direta para frases como `"autorizo"`, `"pode mandar"`, `"sim"`, `"cancela"`, `"não"`.
- **Telemetria de áudio:** RMS normalizado enviado ao HUD via `/ws/ui` (~8 Hz, só com aba aberta).

---

## 5. Cérebro, Roteador Híbrido e Ferramentas (`host/core/brain/`)

Ordem de decisão em `engine.py` (`process_message`):
1. **Aprovação/negação pendente por voz/texto** (se houver modal aberto).
2. **Filtro de memória explícita** (`"lembra que..."`).
3. **Multi-etapas (`autonomy.py`):** `split_multi_step_command()` (protege comandos de WhatsApp e pesquisa que contenham `"e"`).
4. **Roteador rápido PT-BR (`router.py`, `< 5 ms`, zero LLM):** resolve comandos claros com tolerância a erros de STT (ex.: Discord `call`/`cal`/`calda`/`cow`/`calo`/`qual`, WhatsApp curto/completo, música sempre no Spotify, apps, sites, lembretes, modos `jogo`/`filme`/`estudo`, calculadora AST, hora/data, saúde do notebook, `repete`).
5. **LLM Local (`llm.py` + `llama-server.exe`):** loop **ReAct até 3 passos** usando `Qwen2.5-1.5B-Instruct Q4_K_M` (`n_ctx=2048`, `n_threads=4`, `temp=0.35`, `max_tokens=320`), com injeção de até 5 memórias relevantes via FTS5.

### Catálogo Atual: **35 Ferramentas do Cérebro**
- **Host local (`< 1 ms`):** `host.time_date`, `host.calc`, `host.health`, `host.list_reminders`, `host.repeat_last`, `reminder.add`
- **Internet & Mídia:** `web.search`, `spotify.current_track`, `spotify.volume`, `pc.open_spotify`, `pc.media`
- **Apps, Arquivos e Desktop no PC:** `pc.ping`, `pc.system_info`, `pc.list_apps`, `pc.open_app`, `pc.open_any_app`, `pc.discover_apps`, `pc.close_app`, `pc.restart_app`, `pc.list_processes`, `pc.list_windows`, `pc.active_window`, `pc.organize_window`, `pc.list_monitors`, `pc.open_url`, `pc.open_folder`, `pc.file_search`, `pc.file_info`, `pc.shortcut`, `pc.clipboard_get`, `pc.clipboard_set`, `pc.batch_run`, `pc.power`
- **Comunicação Desktop:** `pc.discord`, `pc.whatsapp_send`

---

## 6. Inventário Completo do PC Agent (`v0.7.2` — **33 Ações**)

| Categoria | Ações Registradas |
|---|---|
| Diagnóstico & Sistema | `system.ping`, `agent.info`, `system.info`, `process.list`, `monitor.list` |
| Aplicativos & Jogos | `app.list_allowed`, `app.open`, `app.open_any` *(Menu Iniciar, Desktop, OneDrive, Steam, Epic, `.url`)*, `app.close`, `app.restart`, `app.discover` |
| Janelas & Desktop | `window.list`, `window.active`, `window.control`, `window.organize`, `desktop.shortcut`, `clipboard.get`, `clipboard.set` |
| Mídia & Web | `media.control`, `media.open_spotify`, `browser.open_url` *(segundo plano por padrão via `SW_SHOWMINNOACTIVE`)*, `folder.open` |
| Arquivos (read-only) | `file.search`, `file.info` |
| Energia & Lote | `power.control`, `batch.run` *(máx. 10 passos, sem recursão)* |
| Áudio Remoto | `audio.list_outputs`, `audio.play_start`, `audio.play_chunk`, `audio.play_end`, `audio.stop` |
| Comunicação Desktop | `discord.control` *(open/join/mute/deafen/disconnect via `MapVirtualKeyW` + hold 80ms)*, `whatsapp.send_message` *(URI oficial `whatsapp://send`, confirmação obrigatória)* |

**Empacotamento:** `dist/pacote_pc_principal/` contém `JARVIS-PCAgent.exe` (21.1 MB), `iniciar_invisivel.vbs`, `instalar_inicio_automatico.bat`, `remover_inicio_automatico.bat`, `config.agent.example.toml` e `LEIA-ME.txt`.

---

## 7. Memória e Banco de Dados (`host/memory/`)

- **SQLite** em `host/data/jarvis_memory.sqlite3` com **`WAL mode`**, `PRAGMA synchronous = NORMAL`, `busy_timeout = 5000`.
- **Busca full-text:** tabela virtual **`FTS5`** com triggers de sincronia automática (`memories_ai`, `memories_ad`, `memories_au`) e fallback `LIKE`.
- **Filtro seletivo (`filter.py`):** descarta conversas triviais/efêmeras, bloqueia segredos (`senha`, `token`, `CPF`, cartões), salva apenas preferências, projetos e pedidos explícitos (`"lembra que..."`).
- **Tabelas e poda:** `memories` (upsert por `category, key`), `history` (máx. 500 linhas, `search_history()`), `research_history` (máx. 150 linhas), `reminders` (disparo automático falado/visual).

---

## 8. Interface Visual (`host/interface/`)

- Stack pura: HTML5 + CSS3 + JS vanilla (zero React/Node/bundler), servida pelo FastAPI com WebSocket `/ws/ui`.
- **Modo espera minimalista:** tela escura com núcleo holográfico `J.A.R.V.I.S.`, anéis em contra-rotação, visualizador de áudio de 16 barras e chips discretos no topo (`PC ONLINE/OFFLINE`, `MIC`, `PAINEL`).
- **Gaveta lateral direita (`460px`):** 6 guias separadas — **`COMANDOS`** (chat, Mídia, Discord, Atalhos, URL 2º plano, feed), **`CONTROLE`**, **`PC & APPS`**, **`MEMÓRIA`** (fatos + lembretes), **`SAÚDE`** (monitoramento ao vivo a cada 4s + `Liberar RAM`) e **`CONFIG`** (pareamento LAN + voz/áudio).
- **Temas persistidos (`localStorage`):** `Arc Cyan`, `Stark Gold`, `Emerald Matrix`, `Crimson Iron`.
- **Atalhos instalados no Host:** `Desktop\JARVIS.lnk` e `Startup\JARVIS-Host.lnk`.

---

## 9. Limitações Reais e Pontos para Um Engenheiro Elevar o Nível

Esta é a parte mais honesta e valiosa para revisão arquitetural:

| # | Problema / Débito Técnico Atual | Impacto Real | Solução Recomendada (Próximo Nível) |
|---|---|---|---|
| 1 | **Descoberta de jogos incompleta** (ex.: Rocket League não encontrado em alguns PCs) | `app.open_any` só cobre `.lnk`, `.url`, Steam `acf` e Epic `*.item` | Ler registro `HKLM\...\Uninstall` + `shell:AppsFolder` (UWP/Xbox/Microsoft Store) + cache persistente em JSON com índice rápido |
| 2 | **Controle do Discord baseado em hotkeys/GUI** (`Ctrl+K`, `Ctrl+Alt+Shift+D`, `Ctrl+Alt+S`) | Sensível a foco de janela, jogos em tela cheia, e depende de atalho configurado manualmente para `disconnect` | Migrar para **Discord Local RPC** (`discord-ipc-0` named pipe) onde aplicável, ou manter fallback de hotkey + feedback de estado real |
| 3 | **Envio no WhatsApp usa `os.startfile(whatsapp://)` + `sleep(1.5)` + `VK_RETURN`** | Timing cego (pode apertar Enter antes do app focar ou se o PC estiver sob carga) | Verificar janela/foco real do WhatsApp via `EnumWindows` antes de enviar `Enter` + permitir cadastrar contatos pelo HUD |
| 4 | **Wake word no Vosk `small-pt-0.3` gera falsos positivos/erros** | Precisa de ~35 aliases fonéticos e às vezes confunde palavras comuns | Trocar detector passivo por **`openWakeWord`** (modelo neural custom `"JARVIS"` em ONNX, ~5–15 MB RAM, altíssima precisão) |
| 5 | **Roteador baseado em regex (`router.py` ~600 linhas)** | Escala mal com novas intenções; risco de colisão entre regras | Evoluir para **classificador semântico local leve** (ex.: embeddings `multilingual-e5-small` ou function-calling dedicado) + manter regex só como fast-path crítico |
| 6 | **Tamanho do `JARVIS-PCAgent.exe` (21.1 MB)** | `numpy` + `sounddevice` embutidos só para playback de headset remoto | Separar módulo de áudio opcional ou usar `winsound`/WASAPI nativo quando dispositivo padrão bastar (reduz `.exe` para ~8–10 MB) |
| 7 | **Sem TLS ativado por padrão na LAN** (`ws://`) | Em Wi-Fi compartilhado, comandos pós-handshake trafegam em texto claro (token nunca trafega!) | Ativar `wss://` com certificado local autoassinado (o script `scripts/generate_cert.py` já existe!) |
| 8 | **Sem observabilidade estruturada / tracing** | Difícil depurar por que um comando de voz errou (mic → Vosk → Whisper → router → WS → agent) | Criar **pipeline trace ID** ponta-a-ponta com JSONL e painel de diagnóstico em tempo real no HUD |
| 9 | **Sem streaming de tokens / TTS por sentença** | Quando o `Qwen2.5-1.5B` responde textos maiores, espera tudo terminar antes de falar | Fazer streaming SSE do `llama-server.exe` + fila de sentenças no Piper (latência percebida cai de ~5s para ~1s) |
| 10 | **Sem visão computacional / OCR ativo** | Item 12 da Ficha Técnica ainda não implementado | Adicionar captura de tela autorizada + OCR (`tesseract` ou `rapidocr-onnxruntime` em CPU) no Host |
| 11 | **Roteador Spotify Secret exposto em chat anterior** | Risco baixo se privado, mas má prática | Rotacionar `SPOTIPY_CLIENT_SECRET` no Spotify Developer Dashboard |

---

## 10. Estrutura de Arquivos Principal

```text
c:\JARVIS\
├── shared/                 # protocol.py, security.py, runtime.py
├── host/
│   ├── core/               # config.py, state.py, approvals.py, autonomy.py
│   │   └── brain/          # engine.py, router.py, llm.py, tools.py, prompts.py, local_utils.py
│   ├── voice/              # manager.py, stt.py (Vosk), whisper_stt.py, tts.py (Piper), devices.py, remote_audio.py
│   ├── memory/             # store.py (SQLite WAL+FTS5), filter.py
│   ├── tools/              # web_search.py, spotify_client.py
│   ├── network/            # server.py, agent_registry.py, routers/{voice,brain,memory,web,system}.py
│   ├── interface/          # index.html, styles.css, app.js
│   └── main.py
├── pc_agent/
│   ├── agent.py, config.py, logging_setup.py
│   └── actions/            # registry.py, apps.py, windows.py, media_and_web.py, audio.py,
│                           # files.py, desktop.py, discord.py, whatsapp.py, system_info.py
├── scripts/                # build_executables.py, download_llm_*.py, download_voice_models.py,
│                           # generate_token.py, generate_cert.py, instalar_atalhos_host.ps1
├── tests/                  # 16 arquivos de teste (47/47 passando)
└── docs/                   # ARQUITETURA.md, STATUS.md, FICHA_TECNICA.md
```
