# PROJETO JARVIS — Assistente Pessoal Autônomo

Assistente pessoal modular inspirado no JARVIS, projetado para executar **100% da inteligência no Notebook (Host)** (i5 10ª geração, 8 GB RAM, SSD, Windows 11) e manter um **agente extremamente leve no PC Principal** (apenas execução de ações autorizadas — zero IA, zero GPU, zero portas abertas).

> Status detalhado: [docs/STATUS.md](docs/STATUS.md)  
> Arquitetura e análise de hardware: [docs/ARQUITETURA.md](docs/ARQUITETURA.md)

---

## Estrutura do Projeto

```
JARVIS/
├── shared/                     # Protocolo JSON v1 e segurança HMAC mútua (stdlib puro)
├── host/                       # Servidor principal, cérebro, voz, memória e UI (Notebook)
│   ├── core/                   # Configuração (TOML + .env) e logging rotativo
│   ├── network/                # Servidor FastAPI + WebSocket + AgentRegistry (RPC)
│   ├── voice/                  # (Etapa 4) Vosk + Piper
│   ├── memory/                 # (Etapa 7) SQLite
│   ├── tools/                  # (Etapas 5-6) Ferramentas e Playwright lazy
│   ├── interface/              # (Etapa 3) Dashboard futurista
│   ├── models/                 # Modelos offline locais (não versionados)
│   ├── data/                   # Logs, SQLite e certs locais (não versionados)
│   ├── main.py
│   └── requirements.txt
├── pc_agent/                   # Agente ultraleve do PC Principal (sem IA / sem GPU)
│   ├── actions/                # Allowlist estrita de ações autorizadas
│   ├── agent.py                # Cliente WS persistente + reconexão + auth mútua
│   ├── config.py
│   ├── logging_setup.py
│   └── requirements.txt
├── scripts/                    # Utilitários (token seguro, TLS local opcional)
├── tests/                      # Testes unitários e de integração reais
└── docs/                       # Arquitetura e status do projeto
```

---

## Como Executar com Executáveis (`.exe`) — Recomendado

### Notebook (Host Principal)
1. Dê um duplo clique em `dist\JARVIS-Host.exe` (ou copie para onde preferir).
2. Na primeira execução, ele gera automaticamente o `JARVIS_SHARED_TOKEN` em `.env` ao lado do `.exe` e mostra:
   - O **token** para copiar no PC Principal.
   - Os **IPs da rede local** (ex.: `ws://192.168.1.100:8765/ws/agent`).
3. Para consultar o token novamente depois: `JARVIS-Host.exe --show-token`.

### PC Principal (Agente Leve — não precisa instalar Python)
1. Copie a pasta `dist\pacote_pc_principal\` para o PC Principal (ex.: `C:\JARVIS-Agent`).
2. Dê um duplo clique em `JARVIS-PCAgent.exe`.
3. Na primeira execução, o assistente pergunta o **IP do Notebook**, o **token** exibido pelo Host e o **nome do PC** (`pc-principal`), salva `.env` ao lado do `.exe` e conecta automaticamente.
4. Para reconfigurar depois: `JARVIS-PCAgent.exe --setup`.

### Regerar os Executáveis
Execute `build_executables.bat` (ou `python scripts\build_executables.py` com o `.venv` ativo).

---

## Como Executar via Python (Desenvolvimento)

### 1. Pré-requisito
- **Python 3.11** (recomendado) no Notebook e no PC Principal.

### 2. Preparar o Notebook (Host Principal)

```powershell
cd C:\JARVIS
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r host\requirements.txt

# Gera um token secreto de 256 bits e salva no arquivo .env
python scripts\generate_token.py --write-env

# Opcional: copie e ajuste configurações
Copy-Item config.host.example.toml config.host.toml
```

Inicie o servidor Host:

```powershell
python -m host.main
```

Por padrão o servidor sobe em `http://0.0.0.0:8765` com:
- `/ws/agent`: endpoint WebSocket autenticado (somente IPs da LAN privada/loopback + HMAC-SHA256 mútuo).
- `/health`: checagem simples de saúde.
- `/api/status`: status geral e agentes conectados (restrito a `localhost` por padrão).
- `/api/agents/{agent_id}/ping`: mede latência RTT em ms.
- `/api/agents/{agent_id}/command`: envia uma ação autorizada ao PC Agent.

> **Firewall do Windows (Notebook):** na primeira execução na rede local, permita o Python apenas em **Redes Privadas**. Não abra portas no roteador!

### 3. Preparar o PC Principal (Agente Leve)

Copie apenas as pastas `pc_agent/`, `shared/`, `config.agent.example.toml` (ou clone o projeto) para o PC Principal:

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r pc_agent\requirements.txt

Copy-Item config.agent.example.toml config.agent.toml
```

Crie um `.env` no PC Principal com o **mesmo** `JARVIS_SHARED_TOKEN` gerado no Notebook e o IP da LAN do Notebook:

```env
JARVIS_SHARED_TOKEN=COLE_O_TOKEN_DO_NOTEBOOK_AQUI
JARVIS_HOST_URL=ws://IP_DO_NOTEBOOK:8765/ws/agent
JARVIS_AGENT_ID=pc-principal
```

Inicie o agente:

```powershell
python -m pc_agent.agent
```

O PC Principal **não abre nenhuma porta de escuta** — ele cria uma conexão WebSocket de saída persistente até o Notebook, autentica mutuamente e reconecta automaticamente se a rede oscilar.

### 4. Testar a Comunicação

Com os dois rodando, no Notebook:

```powershell
# Ver status e latência
Invoke-RestMethod http://127.0.0.1:8765/api/status | ConvertTo-Json -Depth 5

# Ping bidirecional com RTT real
Invoke-RestMethod -Method Post http://127.0.0.1:8765/api/agents/pc-principal/ping

# Consultar metadados do agente (confirma ai_loaded=false, gpu_used=false)
Invoke-RestMethod -Method Post http://127.0.0.1:8765/api/agents/pc-principal/command -ContentType "application/json" -Body '{"action":"agent.info"}'
```

### 5. Executar Testes Automatizados

```powershell
.\.venv\Scripts\Activate.ps1
pytest -v
```

### 6. TLS Opcional (`wss://` na LAN)

Mesmo sem TLS o token nunca trafega pela rede (challenge-response HMAC-SHA256). Para criptografar também todo o tráfego na rede local:

```powershell
pip install cryptography
python scripts\generate_cert.py --ip 127.0.0.1 --ip 192.168.1.100
```

Depois ative `tls_enabled = true` em `config.host.toml`, copie **apenas** `host/data/certs/host.crt` para o PC Principal e defina `tls_ca_cert_path` no `config.agent.toml`.
