# Arquitetura Técnica e Análise de Viabilidade — Projeto JARVIS

> Documento vivo da arquitetura do assistente pessoal autônomo JARVIS.

---

## 1. Análise de Viabilidade com o Hardware Disponível

### Notebook (Host Principal)
- **CPU:** Intel Core i5 10ª geração (tipicamente 4 núcleos / 8 threads, ~1.0–4.2 GHz)
- **RAM:** 8 GB (~4.4–5.0 GB úteis após Windows 11)
- **Armazenamento:** SSD
- **SO:** Windows 11

| Subsistema | Estratégia | RAM estimada | Viabilidade |
|---|---|---|---|
| Sistema operacional (Windows 11) | Base | ~3.0–3.6 GB | — |
| Servidor Host (FastAPI + WebSocket + SQLite) | Sempre ativo | ~70–120 MB | Alta |
| Interface visual (HTML/CSS/JS em navegador) | Sob demanda | ~150–300 MB | Alta |
| Wake word / STT (Vosk small PT-BR) | Sempre ativo | ~80–130 MB | Alta |
| TTS offline (Piper `pt_BR-faber-medium`) | Carregado sob demanda ou residente | ~60–150 MB | Alta |
| LLM local (Qwen2.5-3B-Instruct Q4_K_M via `llama.cpp`) | Carregado sob demanda ou residente | ~2.0–2.3 GB | Média-Alta (4–8 tok/s CPU) |
| Alternativa leve (Qwen2.5-1.5B-Instruct Q4_K_M) | Padrão seguro sob pressão de RAM | ~1.0–1.2 GB | Alta (10–15 tok/s CPU) |
| Pesquisa web (DuckDuckGo + `httpx` + parser) | Sob demanda | ~30–80 MB | Alta |
| Navegador Playwright (Chromium headless) | **Lazy** (abre e fecha por tarefa) | ~250–600 MB pico | Média (exige fechamento automático) |

**Orçamento realista no pior cenário (LLM 3B + Voz + Host + UI + Busca):**
`~3.3 (OS) + 0.1 (Host) + 0.25 (UI) + 0.12 (Vosk) + 0.12 (Piper) + 2.2 (LLM 3B) + 0.08 (Busca) = ~6.17 GB`.
Se o Playwright abrir simultaneamente, aproxima-se de **~6.8 GB** (ainda viável em SSD com pagefile, mas próximo do limite — o uso de Qwen2.5-1.5B Q4_K_M libera ~1 GB extra quando desejado).

**Conclusão:**
- É **inviável** rodar modelos locais de 7B/8B no notebook (só o peso Q4 ocupa ~4.8 GB).
- É **viável** rodar todo o pipeline 100% offline com **Qwen2.5-3B Q4_K_M** (ou **1.5B** se o usuário preferir mais folga/velocidade), **Vosk PT-BR**, **Piper TTS** e **Playwright sob demanda**.
- Manteremos uma interface `LLMProvider` plugável para permitir, se desejado futuramente, usar outra fonte sem acoplar o sistema.

### PC Principal (Executor Leve)
- **CPU:** AMD Ryzen 7 5700G | **GPU:** RTX 5060 8 GB | **RAM:** 16 GB | **SO:** Windows
- **Regra absoluta:** 0% de uso de GPU, 0 modelos de IA, 0 reconhecimento de voz, 0 servidor principal.
- **Consumo do `pc_agent`:** ~20–35 MB de RAM, < 0.5% de CPU ocioso.

---

## 2. Limitações e Riscos Identificados

| Risco | Impacto | Mitigação Arquitetural |
|---|---|---|
| Pressão de memória (8 GB RAM no notebook) | Travamentos ou paginação excessiva | Playwright sob demanda; fechamento após uso; LLM quantizado 1.5B/3B; opção de `unload` automático por ociosidade |
| Latência de resposta do LLM em CPU | Respostas em ~3–15s dependendo do tamanho | Streaming de tokens + TTS por sentença; prompt curto e estruturado; *tool calling* direto para tarefas simples |
| Precisão do Vosk em frases longas/ruído | Erros de transcrição em PT-BR | Vosk sempre ativo só para *wake word* ("JARVIS"); avaliação opcional de `faster-whisper tiny/base` int8 para o comando pós-ativação |
| Injeção de prompt via páginas web | Navegação maliciosa tentar acionar ações no PC | Separação estrita entre dados externos (não confiáveis) e instruções do sistema; allowlist + confirmação explícita para ações críticas |
| Segurança na rede local | Acesso indevido ao agente do PC | `pc_agent` faz conexão **de saída** (não abre porta); autenticação mútua HMAC-SHA256 com nonce anti-replay; filtro de IP RFC1918/LAN; suporte opcional a TLS (`wss://`); zero shell arbitrário |
| Reprodução de áudio no headset do PC | Usuário quer falar no notebook e ouvir no PC | Host sintetiza o áudio localmente (Piper) e envia bytes WAV/PCM pelo WebSocket existente; PC apenas reproduz no dispositivo configurado |
| Quedas de Wi-Fi / suspensão do notebook | Perda de controle do PC | Heartbeat bidirecional (ping/pong) com detecção rápida + reconexão exponencial com *jitter* |

---

## 3. Arquitetura Final

```
┌───────────────────────────────────────────────┐          ┌───────────────────────────────┐
│        NOTEBOOK (HOST PRINCIPAL)              │          │   PC PRINCIPAL (EXECUTOR)     │
│  Intel i5 10ª gen | 8 GB RAM | SSD | Win 11   │          │   Ryzen 7 | RTX 5060 | 16 GB  │
│                                               │          │                               │
│  ┌─────────────────────────────────────────┐  │          │  ┌─────────────────────────┐  │
│  │ Interface Web Futurista (HTML/CSS/JS)   │  │          │  │ pc_agent                │  │
│  └──────────────────▲──────────────────────┘  │          │  │ - Cliente WS de saída   │  │
│                     │ WS/HTTP local           │          │  │ - Auth HMAC mútua       │  │
│  ┌──────────────────▼──────────────────────┐  │          │  │ - Reconexão automática  │  │
│  │ Core / FastAPI Server (host/network)    │  │  WS/WSS  │  │ - Heartbeat + RTT       │  │
│  │ - AgentRegistry (RPC bidirecional)      │◄─┼──────────┼──┤ - ActionRegistry        │  │
│  │ - Auth HMAC mútua + filtro IP LAN       │  │  (LAN)   │  │   (allowlist estrita)   │  │
│  └────┬─────────┬──────────┬─────────┬─────┘  │          │  │ - Reprodução áudio*     │  │
│       │         │          │         │        │          │  │   (*Etapa 4, sem IA)    │  │
│  ┌────▼──┐ ┌────▼───┐ ┌────▼───┐ ┌───▼─────┐  │          │  └─────────────────────────┘  │
│  │ Voz   │ │ Cérebro│ │ Busca  │ │ Memória │  │          │  Nenhuma porta aberta!        │
│  │ Vosk/ │ │ llama. │ │ DDG +  │ │ SQLite  │  │          │  Nenhuma IA / 0% GPU!         │
│  │ Piper │ │ cpp    │ │ PW*    │ │         │  │          └───────────────────────────────┘
│  └───────┘ └────────┘ └────────┘ └─────────┘  │
│  (*Playwright lazy)                           │
└───────────────────────────────────────────────┘
```

---

## 4. Protocolo de Comunicação (v1)

- **Transporte:** WebSocket bidirecional persistente (`ws://` ou `wss://` com TLS).
- **Direção da conexão:** `pc_agent` → `host` em `/ws/agent`. O PC principal **não abre portas de escuta**.
- **Envelope JSON comum (`shared/protocol.py`):**
  ```json
  {
    "version": "1.0",
    "type": "auth.challenge | auth.response | auth.ok | ping | pong | command | result | event | error",
    "id": "uuid-ou-identificador",
    "timestamp": "2026-12-24T15:51:00.000000+00:00",
    "payload": {}
  }
  ```
- **Handshake de autenticação mútua (o token nunca trafega pela rede):**
  1. Host valida IP de origem (apenas LAN privada ou loopback por padrão).
  2. Host envia `auth.challenge` com `nonce` aleatório de 256 bits (`secrets.token_hex(32)`).
  3. Agent responde `auth.response` com `agent_id`, `timestamp` e `signature = HMAC-SHA256(token, "client:{agent_id}:{nonce}:{timestamp}:{version}")`.
  4. Host valida `agent_id` na allowlist, janela anti-replay (`±60s`) e assinatura via `hmac.compare_digest`.
  5. Host responde `auth.ok` com `server_signature = HMAC-SHA256(token, "server:{agent_id}:{nonce}:{server_timestamp}:{version}")`, intervalo de heartbeat e timeout.
  6. Agent valida `server_signature` (garante que está conectado ao verdadeiro Host JARVIS!).
- **Heartbeat e Reconexão:**
  - Host envia `ping` periodicamente (padrão: 15s) e mede RTT em ms ao receber `pong`.
  - Se não houver `pong` dentro do timeout (padrão: 10s), o Host encerra a sessão como *stale*.
  - `pc_agent` tenta reconectar com *exponential backoff* (1s → 2s → 4s … até 30s) + *jitter* de ±20%.
  - Se o mesmo `agent_id` reconectar antes da detecção de timeout da conexão anterior, a conexão antiga é substituída com segurança (evita sessões zumbis).
- **Ações da Etapa 1 (estritamente leitura inofensiva):**
  - `system.ping`: confirma conectividade e retorna timestamp do agente.
  - `agent.info`: retorna metadados leves do agente (versão, plataforma, uptime, ações registradas).
  - Qualquer outra ação retorna erro `ACTION_NOT_ALLOWED`.

---

## 5. Dependências Gratuitas por Etapa

| Etapa | Host (Notebook) | PC Agent (Executor) |
|---|---|---|
| **1 — Comunicação** | `fastapi`, `uvicorn[standard]`, `websockets`, `pydantic`, `python-dotenv`, `pytest`, `pytest-asyncio`, `httpx` | `websockets`, `python-dotenv` *(apenas 2 pacotes leves!)* |
| **2 — Controle do PC** | *(sem novas)* | `psutil`, `pywin32` *(janelas/processos Windows)* |
| **3 — Interface** | HTML/CSS/JS puro (zero build Node) | *(nenhuma)* |
| **4 — Áudio** | `vosk`, `sounddevice`, `numpy`, `piper-tts` | `sounddevice` *(ou `winsound` nativo para WAV)* |
| **5 — Cérebro** | `llama-cpp-python` (CPU) ou binário `llama-server` | *(nenhuma)* |
| **6 — Pesquisa** | `duckduckgo-search`, `trafilatura`, `beautifulsoup4`, `playwright` | *(nenhuma)* |
| **7 — Memória** | `sqlite3` (stdlib Python) | *(nenhuma)* |
| **Opcional TLS** | `cryptography` (geração de cert local para `wss://`) | *(nenhuma — usa `ssl` stdlib)* |

---

## 6. Plano Detalhado da Etapa 1

1. **Contratos compartilhados (`shared/`):**
   - `protocol.py`: tipos de mensagem, versão, envelope validado, códigos de erro, construção de mensagens.
   - `security.py`: geração de token seguro, challenge/HMAC mútuo (cliente e servidor), janela anti-replay, verificação de IP privado/LAN.
2. **Núcleo de configuração e logs do Host (`host/core/`):**
   - `config.py`: leitura de `config.host.toml` (`tomllib` nativo) + variáveis `.env`.
   - `logging_setup.py`: logger estruturado com saída no console e arquivo rotativo em `host/data/logs/`.
3. **Servidor e gerenciador de agentes (`host/network/`):**
   - `agent_registry.py`: sessão do agente, heartbeat bidirecional, RTT, RPC `send_command` com `Future` + timeout, histórico de eventos/desconexões.
   - `server.py`: FastAPI com `/health`, `/api/status`, `/api/agents`, `/api/agents/{agent_id}/command`, `/api/agents/{agent_id}/ping`, `/ws/agent` (proteção opcional de API local via chave ou bind em loopback `127.0.0.1` — por padrão a API REST só aceita requisições locais!).
4. **Agente leve do PC (`pc_agent/`):**
   - `config.py`: leitura de `config.agent.toml` + `.env`.
   - `logging_setup.py`: auditoria rotativa de ações recebidas.
   - `actions/registry.py`: arquitetura allowlist extensível (Etapa 1: `system.ping` e `agent.info`).
   - `agent.py`: loop de conexão persistente, autenticação mútua, reconexão exponencial com jitter, resposta a ping/comandos, parada graciosa por `SIGINT`/`SIGTERM`.
5. **Scripts auxiliares (`scripts/`):**
   - `generate_token.py`: gera token forte de 256 bits.
   - `generate_cert.py`: gera certificado TLS autoassinado para `wss://` opcional.
6. **Testes automatizados (`tests/`):**
   - `test_security.py`: assinatura válida/inválida, replay expirado, falsificação de servidor, IPs LAN vs IP público.
   - `test_protocol.py`: serialização, validação de envelope, campos obrigatórios, tamanho máximo.
   - `test_communication.py`: testes reais de integração Host ↔ Agent (autenticação mútua, token inválido rejeitado com 4401, `agent_id` não autorizado rejeitado, RPC `system.ping` e `agent.info`, ação não permitida bloqueada, medição de RTT, reconexão automática após queda do servidor, substituição segura de sessão duplicada).
