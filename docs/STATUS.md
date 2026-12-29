# Status do Desenvolvimento — Projeto JARVIS

Última atualização: **v0.7.5 CONCLUÍDA — Wake word limpa, LLM otimizado p/ 8 GB RAM, WhatsApp com foco real, Agendador Windows**

## Melhorias Aplicadas (v0.7.5)
- [x] **Wake word sem falsos positivos ([stt.py](file:///c:/JARVIS/host/voice/stt.py)):** removidos `jardim`, `jamais`, `chaves`, `james`, `jazz`, `ja disse`, `ja fiz`, `ja vez` e ajustado fuzzy threshold (`0.66` → `0.72`).
- [x] **LLM local otimizado para 8 GB RAM ([config.py](file:///c:/JARVIS/host/core/brain/config.py), [llm.py](file:///c:/JARVIS/host/core/brain/llm.py)):** `n_ctx=1536`, `n_batch=256`, `n_ubatch=128`, **`-np 1`** (slot único), **`-ctk q8_0 -ctv q8_0`** (KV cache quantizado em Q8), **`-fa on`** (Flash Attention), `--no-warmup`, `max_tokens=140`, `idle_unload_seconds=180` — smoke test real: cold start + resposta em **`3.33s`**, unload libera **100% da RAM**.
- [x] **Spotify sempre em segundo plano ([tools.py](file:///c:/JARVIS/host/core/brain/tools.py), [media_and_web.py](file:///c:/JARVIS/pc_agent/actions/media_and_web.py)):** `background=True` garantido + `--minimized` + minimização automática e restauração de foco se o app roubar a janela.
- [x] **Playlist padrão `"11.05"` ([router.py](file:///c:/JARVIS/host/core/brain/router.py)):** pedir `"ouvir música"` ou `"minha playlist"` toca **`11.05`** por padrão (`SPOTIFY_DEFAULT_PLAYLIST`).
- [x] **WhatsApp com verificação real de foco ([whatsapp.py](file:///c:/JARVIS/pc_agent/actions/whatsapp.py)):** aguarda a janela do WhatsApp estar em primeiro plano (`_wait_for_whatsapp_focus`) antes de enviar `Enter`.
- [x] **Início automático confiável no Windows 11:** tarefa **`JARVIS-Host`** registrada no Agendador de Tarefas (trigger `AtLogOn`, funciona na bateria, auto-restart até 3×).

## Melhorias Aplicadas (v0.7.3)
- [x] **Confirmação por voz tolerante ([engine.py](file:///c:/JARVIS/host/core/brain/engine.py), [manager.py](file:///c:/JARVIS/host/voice/manager.py)):** captura direta por RMS quando há autorização pendente (mesmo antes do Vosk emitir texto parcial) e matching por regex natural (`"sim, eu autorizo, pode mandar!"`) com prioridade de segurança para negação (`"não autorizo"`).
- [x] **Pesquisa web real e muito mais rápida ([web_search.py](file:///c:/JARVIS/host/tools/web_search.py), [router.py](file:///c:/JARVIS/host/core/brain/router.py), [tools.py](file:///c:/JARVIS/host/core/brain/tools.py)):** `ddgs` com `region="pt-br"` + fallback `wt-wt`, `max_pages=1` com timeout `3.5s`, e detecção automática de perguntas faladas **sem `?`** (`quem é`, `o que é`, `onde fica`, `quanto custa`, `por que`, `me fala sobre`).
- [x] **Música exata no Spotify ([router.py](file:///c:/JARVIS/host/core/brain/router.py), [spotify_client.py](file:///c:/JARVIS/host/tools/spotify_client.py)):** preserva palavras internas do título (`de`, `do`, `da`, `a`, `o`), captura frases sem a palavra `"música"` (`"toca evidências do..."`) e ranqueia até 5 resultados no mercado `BR`.
- [x] **Latência e fallback ([config.py](file:///c:/JARVIS/host/core/brain/config.py), [prompts.py](file:///c:/JARVIS/host/core/brain/prompts.py), [engine.py](file:///c:/JARVIS/host/core/brain/engine.py)):** `max_tokens=180` para respostas mais rápidas em CPU e fallback claro quando não entende ou o LLM retorna vazio.
- [x] **Descoberta de jogos e programas ampliada ([apps.py](file:///c:/JARVIS/pc_agent/actions/apps.py), `v0.7.3`):** lê registro de desinstalação do Windows (`HKLM`/`WOW6432Node`/`HKCU`), jogos da **Riot Games** (`Valorant`, `League of Legends`), além de Steam/Epic/Menu Iniciar/Desktop/OneDrive, com matching por sobreposição de palavras e fuzzy (`0.58`).

## Melhorias Aplicadas (Upgrade Geral — Banco, Voz, Cérebro e HUD)
- [x] **Banco SQLite otimizado ([store.py](file:///c:/JARVIS/host/memory/store.py)):** modo `WAL`, `PRAGMA synchronous=NORMAL`, `busy_timeout=5000`, índices em `history`/`memories`/`reminders`, `search_history(query)` e `reminders_pending` em `stats()`.
- [x] **Vosk / Voz ([stt.py](file:///c:/JARVIS/host/voice/stt.py)):** função `clean_stt_transcript()` removendo palavras duplicadas/gagueiras do STT e novos aliases (`jarvix`, `jarviss`, `jarbes`, `jarbs`, `jerviz`, `jervis`, `oi/ei/hey jarvis`).
- [x] **Cérebro & Modos ([router.py](file:///c:/JARVIS/host/core/brain/router.py), [engine.py](file:///c:/JARVIS/host/core/brain/engine.py)):** **`modo jogo`** (Discord Geral + Steam), **`modo filme`** (Netflix), **`modo estudo`/`modo foco`** (desktop limpo + GitHub), e **`repete`** (`host.repeat_last`).
- [x] **Interface HUD ([index.html](file:///c:/JARVIS/host/interface/index.html), [app.js](file:///c:/JARVIS/host/interface/app.js)):** lista de **lembretes pendentes** com botão **`Concluir`** na aba `MEMÓRIA`, tags `FTS5+WAL` em `MEMÓRIA`/`SAÚDE`, e barra rápida do Discord (`DC: Geral`, `Mutar`, `Surdo`, `Sair`).
- [x] **API de Memória ([memory.py](file:///c:/JARVIS/host/network/routers/memory.py)):** `GET /api/memory/history?query=...` para busca no histórico.

## Melhorias Aplicadas (Auditoria Crítica — 2 Mentes)
- [x] **Utilitários locais instantâneos (`< 1 ms`, zero IA, zero `eval`):** `host.time_date` (hora/data/dia da semana em PT-BR), `host.calc` (calculadora AST segura com `+ - * / % raiz`), `host.health` (RAM/CPU do Notebook) e `host.list_reminders` (lembretes pendentes do SQLite).
- [x] **Bugs críticos corrigidos:** `memory=self.memory` adicionado às chamadas `execute_brain_tool` no loop ReAct do LLM e na aprovação por voz; `pc.discord` com `data.ok == False` agora registra erro real no histórico; `split_multi_step_command` não divide mais frases de WhatsApp/pesquisa com `"e"`.
- [x] **Consultas rápidas na internet:** frases de previsão do tempo e cotação (dólar/euro/bitcoin) vão direto para `web.search`.
- [x] **Barra rápida Discord no HUD (`COMANDOS`):** botões `DC: Geral`, `DC: Mutar`, `DC: Surdo` e `DC: Sair` (mantendo a tela de espera minimalista).

## Melhorias Aplicadas (v0.6.0 a v0.7.2)
- [x] **Início automático invisível no PC Principal:** `iniciar_invisivel.vbs`, `instalar_inicio_automatico.bat` e `remover_inicio_automatico.bat` no `dist/pacote_pc_principal/`.
- [x] **Discord Desktop (`discord.control`):** entrar em call (favorita `"Geral"` do `"Good Game"` via `!Geral`), mutar/desmutar microfone (`ctrl+alt+shift+d` por padrão ou `DISCORD_MUTE_KEY`), modo surdo (`ctrl+alt+s` por padrão ou `DISCORD_DEAFEN_KEY`) e desconectar (`DISCORD_DISCONNECT_KEY`), com envio de `scan code` (`MapVirtualKeyW`) e hold de `80ms`.
- [x] **WhatsApp Desktop (`whatsapp.send_message`):** abre o app nativo (`whatsapp://`) e envia mensagens via `WHATSAPP_CONTACTS` com confirmação humana obrigatória **falada por voz** (sem exigir repetir a wake word `"JARVIS"`).
- [x] **Descoberta de jogos ampliada (`app.open_any` / `app.discover`):** suporte a **Epic Games Store** (`Manifests/*.item`), atalhos `.url`, `OneDrive\Desktop` e Steam via registro do Windows.
- [x] **Roteador endurecido (`router.py`):** removidos falsos positivos de música (`"play"` solto / `"spotify"` sem verbo) e ampliadas variações PT-BR/erros de transcrição para Discord e WhatsApp.

## Melhorias Aplicadas (v0.4.0 e v0.5.0)
- [x] **Lançamento universal de aplicativos e jogos (`app.open_any` / `app.discover`):** descobre automaticamente programas no Menu Iniciar, Área de Trabalho, launchers conhecidos e **jogos da Steam** (`libraryfolders.vdf` + `appmanifest_*.acf`), com correspondência por alias/substring/fuzzy e bloqueio rigoroso de shells/ferramentas administrativas (`cmd`, `powershell`, `pwsh`, `regedit`, `diskpart`, `format`, etc.).
- [x] **Segundo plano por padrão (`background=True`):** sites e apps abrem minimizados sem roubar o foco (`SW_SHOWMINNOACTIVE`), exceto quando o usuário pede para ver/assistir ou abre serviços de vídeo (`Netflix`, `Prime Video`, `Disney+`, `Globoplay`, `YouTube`, `Twitch`).
- [x] **21 sites pré-configurados + domínios arbitrários:** comandos como `"abre wikipedia.org"` ou `"abre github.com"` funcionam diretamente no PC Principal.
- [x] **Lembretes por voz/texto:** frases como `"me lembra daqui 10 minutos de beber água"` criam lembretes persistentes no SQLite (`reminder.add`).
- [x] **Novas ações do PC Agent (`v0.5.0`, 31 ações autorizadas):** `app.open_any`, `app.discover`, `app.restart`, `window.active`, `window.organize`, `monitor.list`, `file.search`, `file.info`, `desktop.shortcut`, `clipboard.get`, `clipboard.set`, `batch.run`, além de telemetria de rede (`bytes_sent_mb`, `bytes_recv_mb`).
- [x] **Spotify Premium API (`spotipy`):** reprodução real de músicas e playlists, volume exato/relativo e consulta da faixa atual.
- [x] **STT Híbrido (`Vosk` + `faster-whisper base int8`):** detecção rápida da wake word no Vosk e transcrição de comandos em PT-BR com `faster-whisper`.
- [x] **Nova aba `PC & APPS` no HUD (`host/interface/`):** varredura/busca de todos os apps e jogos do PC Principal com botões **`2º plano`** e **`Ver`**, barra rápida de URL com opção `2º plano` e atalhos rápidos do desktop (`Desktop`, `Print`, `Nova Aba`, `Fechar Aba`, `Tela Cheia`).
- [x] **Executável atualizado:** `dist/pacote_pc_principal/JARVIS-PCAgent.exe` (**v0.5.0**, **21.1 MB**, zero IA e zero GPU no PC Principal).

## Melhorias Aplicadas (Pacote A)
- [x] `host/requirements.txt` atualizado com todas as dependências de Voz, Cérebro e Pesquisa Web.
- [x] `host/network/server.py` reduzido e modularizado em `host/network/routers/` (`voice.py`, `brain.py`, `memory.py`, `web.py`, `system.py`).
- [x] Tarefa em background `_idle_memory_reaper()` ativada no `lifespan` para descarregar o LLM local automaticamente por ociosidade (`idle_unload_seconds`), protegendo os 8 GB RAM.
- [x] **SQLite FTS5** nativo ativado em `host/memory/store.py` (0 MB extra de RAM, busca contextual mais rápida com fallback automático).
- [x] `tests/test_memory.py` isolado em `tmp_path` (`memory_db_path` configurável em `HostConfig`).

## Melhorias Aplicadas (Pacote B)
- [x] **Modelo offline instalado:** `host/models/llm/qwen2.5-1.5b-instruct-q4_k_m.gguf` (**1065.6 MB**).
- [x] **Descoberta e correção crítica de CPU:** a wheel `llama-cpp-python` falhava com `0xc000001d` (`ILLEGAL_INSTRUCTION`) no Intel i5 10ª geração; instalado o **`llama-server.exe` oficial (`ggml-org/llama.cpp b13696`)** via `scripts/download_llm_runtime.py` — dispatch automático de CPU e **liberação real de 100% da RAM** ao descarregar.
- [x] **Spotify Desktop (`spotify:`):** nova ação `media.open_spotify` (`pc.open_spotify`) tenta abrir o app do Spotify primeiro e cai automaticamente para Spotify Web se não estiver instalado.
- [x] **Painel HUD evoluído** (mantendo modo espera limpo só com `J.A.R.V.I.S.` + círculo azul):
  - Seletores reais de **microfone (Notebook)**, **saída do PC (headset)** e **voz Piper**.
  - Abas compactas: **`COMANDOS`** (com histórico visual de chat), **`MEMÓRIA`** (ver/apagar + poda) e **`SAÚDE`** (RAM/CPU do Notebook, RAM do processo JARVIS, status LLM/Voz, SQLite + botão **`Liberar RAM`**).

## Melhorias Aplicadas (Pacote C)
- [x] **Aprovação humana por voz/texto:** dizer `"pode autorizar"` / `"autorizo"` / `"confirmo"` ou `"cancela"` / `"nega"` responde diretamente ao modal de permissão pendente.
- [x] **Loop ReAct (até 3 passos)** no LLM local (`host/core/brain/engine.py`).
- [x] **Proteção CSRF por validação de `Origin`** em `_require_local_api` (bloqueia requisições vindas de sites externos no navegador).
- [x] **Lembretes persistentes em SQLite** (`reminders` + `/api/memory/reminders` + disparo automático falado/visual no loop de manutenção).
- [x] **Build final atualizado:** `dist/pacote_pc_principal/JARVIS-PCAgent.exe` (`v0.3.1`, **21.1 MB**, inclui `media.open_spotify` — 19 ações autorizadas).

## Resumo das Etapas

- [x] **Etapa 1 — Comunicação** *(concluída)*
  - Protocolo JSON v1, autenticação mútua HMAC-SHA256, anti-replay, filtro IP LAN, heartbeat + RTT, reconexão automática.
- [x] **Etapa 2 — Controle do PC + Mídia/Web/Energia + Aprovação Humana** *(concluída)*
  - Allowlist configurável de programas, CPU/RAM/disco, processos, janelas Windows 11 (`pywin32`), mídia e volume nativos, URLs `http/https`, pastas conhecidas, energia com confirmação explícita e modal `AUTORIZAR`/`NEGAR`.
- [x] **Etapa 3 — Interface Visual Futurista** *(concluída)*
  - Modo espera minimalista (`J.A.R.V.I.S.` + circunferência holográfica azul/ciano), WebSocket `/ws/ui`, estados dinâmicos e painel HUD recolhível.
- [x] **Etapa 4 — Áudio e Voz Offline** *(concluída)*
  - `Vosk` PT-BR (`vosk-model-small-pt-0.3`, 30.9 MB) com tolerância fonética para `"JARVIS"` (`jarvir`, `jarves`, `jarviz`, etc.).
  - `Piper TTS` PT-BR (`pt_BR-faber-medium.onnx`, 60.3 MB) — voz masculina neural offline.
  - Seleção separada de microfone e saída (**Notebook** ou **Headset do PC Principal** via chunks no WebSocket, zero IA no PC).
- [x] **Etapa 5 — Cérebro (IA Local)** *(concluída)*
  - `llama-cpp-python` (CPU wheel) + carregamento *lazy* (`Qwen2.5-1.5B` / `3B Q4_K_M`).
  - Roteador híbrido tolerante a linguagem informal/erros de transcrição.
  - Regra aplicada: **música sempre no Spotify**, nunca YouTube.
  - **Confirmação imediata** (*"Ok, abrindo sua playlist no Spotify."*) antes de executar cada ordem.
- [x] **Etapa 6 — Pesquisa Web e Navegador** *(concluída)*
  - DuckDuckGo (`ddgs`) + leitura limpa (`BeautifulSoup4` + `httpx`) + fallback Playwright *lazy*.
  - Proteção contra prompt injection (`<DADOS_EXTERNOS_NAO_CONFIAVEIS>`) e citação real de fontes.
- [x] **Etapa 7 — Memória Seletiva (SQLite)** *(concluída)*
  - Filtro de importância que descarta conversas triviais/efêmeras, bloqueia segredos (`senha`, `token`, `CPF`, cartão) e salva apenas preferências, projetos e pedidos explícitos (`"lembra que..."`).
  - Poda automática (`max_history_rows=500`, `max_research_rows=150`) + CRUD REST + injeção de contexto no LLM.
- [x] **Etapa 8 — Autonomia & Build Final** *(concluída)*
  - Executor de planos com múltiplas etapas (`"abre o spotify e aumenta o volume"`).
  - Interrupção de emergência (`POST /api/emergency-stop` + botão `Parar` na UI).
  - Monitoramento de RAM do Notebook (`GET /api/host/health`) e otimização (`POST /api/host/optimize-memory`).
  - `iniciar_jarvis_host.bat` (Notebook com pilha completa Python: Voz + Cérebro + Pesquisa + Memória) e `dist/pacote_pc_principal/JARVIS-PCAgent.exe` (PC Principal sem precisar de Python!).
