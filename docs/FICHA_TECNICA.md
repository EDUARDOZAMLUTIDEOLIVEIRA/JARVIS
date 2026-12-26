# Ficha Técnica Oficial — Funcionalidades do J.A.R.V.I.S.

Este documento preserva os **21 pilares** definidos para o projeto e serve como matriz de rastreabilidade do que já está concluído, do que entra nas próximas etapas e do que fica no roadmap futuro (respeitando o hardware do Notebook: **Intel Core i5 10ª gen, 8 GB RAM, SSD, Windows 11** e a regra de **zero IA no PC Principal**).

## Mapa de Entrega

| Seção da Ficha Técnica | Status | Etapa / Observação Técnica |
|---|---|---|
| 1. Inteligência artificial e raciocínio | Pendente | **Etapa 5** (`llama.cpp` + Qwen2.5-1.5B/3B Q4_K_M; carregamento *lazy*) e **Etapa 8** |
| 2. Sistema de voz e comunicação | Próxima | **Etapa 4** (`Vosk` PT-BR offline + `Piper TTS` masculino + áudio no notebook ou headset do PC) |
| 3. Controle remoto do PC principal | Base pronta | **Etapas 1–2 concluídas** (apps, janelas, mídia, volume, sites, pastas, energia, processos, CPU/RAM/disco). *Sensores de temperatura/GPU/monitores/rotinas ficam como expansão modular.* |
| 4. Controle do notebook | Parcial | Host já gerencia o próprio servidor/UI/estado; ferramentas locais entram nas **Etapas 5–8** |
| 5. Pesquisa e navegação na internet | Pendente | **Etapa 6** (DuckDuckGo + parser + Playwright sob demanda, citação de fontes, anti-prompt-injection) |
| 6. Memória e aprendizado contextual | Pendente | **Etapa 7** (SQLite: memória de longo prazo editável + histórico de conversas, pesquisas, tarefas e erros) |
| 7. Gerenciamento de arquivos e documentos | Roadmap | Módulo de arquivos/PDFs/planilhas leves com confirmação em exclusões (pós-Etapa 8) |
| 8. Automação de tarefas | Pendente | **Etapa 8** (planos multi-etapas, cancelamento, rotinas e lembretes) |
| 9. Interface visual e painel de controle | Base pronta | **Etapa 3 concluída** (`J.A.R.V.I.S.` futurista em app nativo, estados ao vivo, HUD, modal de aprovação). *Evolui com chat, voz, memória e pesquisas nas Etapas 4–8.* |
| 10. Gerenciamento de jogos e programas | Parcial | Allowlist configurável em `config.agent.toml` já suporta Steam/Discord/jogos; detecção automática e perfis em expansão |
| 11. Notificações e comunicação | Parcial | Toast + feed ao vivo + avisos de conexão/aprovação prontos; alertas sonoros na **Etapa 4** |
| 12. Visão computacional e análise de imagens | Futuro | Depende de modelo multimodal/OCR sob demanda (pesado em 8 GB RAM CPU) |
| 13. Programação e desenvolvimento | Futuro | Módulo/agente especializado com revisão humana obrigatória |
| 14. Conhecimento, estudos e produtividade | Pendente | **Etapas 5, 6 e 7** (LLM + pesquisa web + memória) |
| 15. Segurança e gerenciamento de permissões | Base pronta | HMAC-SHA256 mútuo, anti-replay, filtro IP LAN, allowlist, zero shell irrestrito, aprovação humana (`AUTORIZAR`/`NEGAR`) e logs rotativos. *Botão de interrupção de emergência entra na Etapa 8.* |
| 16. Funcionamento offline e otimização | Base pronta | UI e comunicação 100% offline; voz offline na **Etapa 4**; LLM local na **Etapa 5**; *lazy loading* obrigatório |
| 17. Autonomia e comportamento proativo | Pendente | **Etapa 8** |
| 18. Agentes especializados | Futuro | Orquestração modular sobre as ferramentas das Etapas 5–8 |
| 19. Integrações futuras | Futuro | Casa inteligente, calendários, mensagens oficiais, múltiplos dispositivos |
| 20. Recursos avançados futuros | Futuro | Visualização 3D avançada, fluxos complexos e expansão de ferramentas com autorização |
| 21. Requisitos gerais obrigatórios | Ativo | Tudo no Notebook, PC só executor (0% IA / 0% GPU), gratuito/open-source, modular e seguro |

## Limitações Realistas do Hardware (8 GB RAM CPU)
- **Um modelo pesado por vez:** o notebook não consegue manter simultaneamente LLM 3B + Playwright + visão computacional + múltiplos modelos em paralelo. Tudo será gerenciado sob demanda (*lazy loading*).
- **Zero risco silencioso:** ações destrutivas, exclusões em massa, alterações no sistema ou execução de código novo continuam exigindo confirmação explícita (Seção 15).
- **Arquitetura plugável:** cada módulo (voz, cérebro, busca, memória, agentes, sensores) entra como componente independente para que você possa evoluir o JARVIS sem reconstruir o sistema.
