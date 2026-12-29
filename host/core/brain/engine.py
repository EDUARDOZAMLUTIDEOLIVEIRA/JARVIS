"""Orquestrador principal do Cérebro J.A.R.V.I.S. (roteador híbrido + LLM local + ferramentas)."""

from __future__ import annotations

import asyncio
import json
import logging
import re
from collections.abc import Awaitable, Callable
from typing import Any

from host.core.approvals import ApprovalManager
from host.core.autonomy import EmergencyController, split_multi_step_command
from host.core.brain.config import RECOMMENDED_MODELS, BrainConfig, load_brain_config, save_brain_config
from host.core.brain.llm import LlamaCppProvider, list_installed_llm_models
from host.core.brain.prompts import SYSTEM_PROMPT, build_tool_result_prompt
from host.core.brain.router import match_fast_intent
from host.core.brain.tools import TOOL_ACTION_MAP, execute_brain_tool
from host.core.state import JarvisStateHub, JarvisStatus
from host.memory.store import MemoryStore
from host.network.agent_registry import AgentRegistry
from shared.protocol import ErrorCode

logger = logging.getLogger("jarvis.host.brain.engine")


def _extract_json_tool_call(text: str) -> dict[str, Any] | None:
    """Extrai chamada JSON de ferramenta mesmo se o modelo envolver em ```json ... ```."""
    cleaned = (text or "").strip()
    if not cleaned:
        return None
    fenced = re.search(r"```(?:json)?\s*(\{.*?\})\s*```", cleaned, flags=re.DOTALL)
    candidate = fenced.group(1) if fenced else cleaned
    if not candidate.startswith("{"):
        brace = re.search(r"\{.*\}", candidate, flags=re.DOTALL)
        if not brace:
            return None
        candidate = brace.group(0)
    try:
        parsed = json.loads(candidate)
    except json.JSONDecodeError:
        return None
    if isinstance(parsed, dict) and isinstance(parsed.get("tool"), str) and parsed["tool"] in TOOL_ACTION_MAP:
        return {
            "tool": parsed["tool"],
            "params": parsed.get("params") if isinstance(parsed.get("params"), dict) else {},
            "thought": str(parsed.get("thought", "")),
        }
    return None


def _summarize_tool_result_fast(tool_name: str, result: dict[str, Any]) -> str:
    """Formata resposta curta e natural em PT-BR sem gastar inferência extra."""
    if not result.get("ok"):
        code = result.get("code")
        if code == ErrorCode.CONFIRMATION_REQUIRED.value:
            msg = str(result.get("message") or "").strip()
            if msg and tool_name == "pc.whatsapp_send":
                return f"{msg}. Diga 'autorizo' ou 'pode mandar' para confirmar, ou 'cancela'."
            return "Preciso da sua autorização, senhor. Diga 'autorizo' ou 'pode mandar' para confirmar, ou 'cancela'."
        if code == ErrorCode.AGENT_OFFLINE.value:
            return "O PC Principal está desconectado no momento, senhor."
        return f"Não consegui concluir a ação: {result.get('message', 'erro desconhecido')}."

    data = result.get("data") or {}
    if tool_name == "pc.media":
        labels = {
            "volume_up": "Volume aumentado, senhor.",
            "volume_down": "Volume reduzido, senhor.",
            "mute": "Mudo alternado no PC Principal.",
            "next": "Avancei para a próxima faixa.",
            "previous": "Voltei para a faixa anterior.",
            "play_pause": "Reprodução alternada, senhor.",
            "stop": "Reprodução interrompida.",
        }
        return labels.get(data.get("action", ""), "Comando de mídia executado.")
    if tool_name == "pc.open_spotify":
        if data.get("mode") == "api" and data.get("playing"):
            return f"Tocando {data['playing']} no Spotify, senhor."
        mode = "app do Spotify" if data.get("mode") == "desktop" else "Spotify Web"
        return f"Abrindo no {mode}, senhor."
    if tool_name == "spotify.current_track":
        if not data.get("playing"):
            return data.get("message", "Nenhuma música tocando no momento.")
        return f"Está tocando {data.get('message', '')} no Spotify."
    if tool_name == "spotify.volume":
        return f"Volume do Spotify ajustado para {data.get('volume', '?')}%."
    if tool_name == "pc.open_url":
        return f"Abrindo {data.get('url', 'o site')} no navegador do PC Principal."
    if tool_name == "pc.open_folder":
        return f"Pasta {data.get('folder', '')} aberta no PC Principal."
    if tool_name == "pc.open_app":
        return f"{data.get('name', 'Programa')} aberto no PC Principal."
    if tool_name == "pc.open_any_app":
        return f"{data.get('name', 'Aplicativo')} aberto no PC Principal."
    if tool_name == "pc.discover_apps":
        games = data.get("games") or []
        launchers = data.get("launchers") or []
        return f"Encontrei {data.get('count', 0)} aplicativos instalados ({len(games)} jogos Steam, launchers: {', '.join(launchers) or 'nenhum'})."
    if tool_name == "pc.active_window":
        win = data.get("window") or {}
        if not data.get("has_active"):
            return "Nenhuma janela ativa detectada no PC Principal."
        return f"Janela ativa: {win.get('title', 'sem título')} ({win.get('process_name', '')})."
    if tool_name == "pc.list_monitors":
        return f"Encontrei {data.get('count', 0)} monitor(es) conectado(s) no PC Principal."
    if tool_name == "pc.shortcut":
        return f"Atalho '{data.get('shortcut', '')}' executado no PC Principal."
    if tool_name == "pc.discord":
        if not data.get("ok") and data.get("message"):
            return str(data["message"])
        d_act = data.get("action", "")
        labels = {
            "mute": "Microfone do Discord alternado, senhor.",
            "deafen": "Modo surdo do Discord alternado.",
            "disconnect": "Desconectado da call do Discord.",
            "open": "Discord pronto no PC Principal.",
            "join": f"Conectando à call '{data.get('query') or data.get('target') or ''}' no Discord.",
        }
        return labels.get(d_act, "Comando do Discord executado.")
    if tool_name == "pc.whatsapp_send":
        if data.get("needs_manual_enter") or data.get("sent") is False:
            return str(
                data.get("message")
                or f"Abri a conversa com {data.get('contact', 'o contato')} no WhatsApp com o texto preenchido. Aperte Enter para enviar."
            )
        return f"Mensagem enviada no WhatsApp para {data.get('contact', 'o contato')}."
    if tool_name == "pc.clipboard_get":
        if not data.get("has_text"):
            return "A área de transferência do PC está vazia."
        return f"Texto copiado no PC: {str(data.get('text', ''))[:160]}"
    if tool_name == "reminder.add":
        return f"Lembrete salvo: {data.get('text', '')}."
    if tool_name == "host.time_date":
        return str(data.get("reply", "Não consegui obter a hora atual."))
    if tool_name == "host.calc":
        return str(data.get("reply") or result.get("message") or "Não consegui calcular.")
    if tool_name == "host.health":
        return (
            f"Notebook com {data.get('host_cpu_percent', '?')}% de CPU, "
            f"RAM em {data.get('host_ram_percent', '?')}% ({data.get('host_ram_available_gb', '?')} GB livres) "
            f"e processo JARVIS usando {data.get('jarvis_process_ram_mb', '?')} MB."
        )
    if tool_name == "host.list_reminders":
        rems = data.get("reminders") or []
        if not rems:
            return "Você não tem lembretes pendentes, senhor."
        preview = "; ".join(str(r.get("text", "")) for r in rems[:4])
        return f"Você tem {len(rems)} lembrete(s): {preview}."
    if tool_name == "pc.close_app":
        if not data.get("closed"):
            return data.get("message", "O programa não estava em execução.")
        return f"{data.get('name', 'Programa')} encerrado com sucesso."
    if tool_name == "pc.ping":
        return f"PC Principal online com latência de {data.get('rtt_ms', '?')} ms."
    if tool_name == "pc.system_info":
        cpu = (data.get("cpu") or {}).get("percent", "?")
        mem = data.get("memory") or {}
        return (
            f"PC {data.get('hostname', '')}: CPU em {cpu}%, "
            f"RAM {mem.get('used_gb', '?')} de {mem.get('total_gb', '?')} GB ({mem.get('percent', '?')}%)."
        )
    if tool_name == "pc.list_apps":
        apps = data.get("apps") or []
        names = ", ".join(a.get("name", a.get("id", "")) for a in apps)
        return f"Programas autorizados: {names}."
    if tool_name == "pc.list_windows":
        wins = data.get("windows") or []
        return f"Encontrei {len(wins)} janelas abertas no PC Principal."
    if tool_name == "pc.power":
        action = data.get("action", "")
        if action == "lock":
            return "Sessão do PC Principal bloqueada, senhor."
        if action == "cancel_shutdown":
            return "Desligamento agendado cancelado."
        return f"Ação de energia '{action}' enviada ao PC Principal."
    if tool_name == "web.search":
        summary = (data.get("summary") or "").strip()
        sources = data.get("sources") or []
        if not summary:
            return "Não encontrei evidências suficientes na pesquisa, senhor."
        if sources:
            first_src = sources[0].get("title") or sources[0].get("url")
            return f"{summary} (Fonte: {first_src})"
        return summary
    return "Concluído, senhor."


class JarvisBrain:
    """Combina roteador rápido + LLM local quantizado + execução segura de ferramentas."""

    def __init__(
        self,
        registry: AgentRegistry,
        approvals: ApprovalManager,
        state_hub: JarvisStateHub,
        memory: MemoryStore | None = None,
        emergency: EmergencyController | None = None,
    ) -> None:
        self.registry = registry
        self.approvals = approvals
        self.state_hub = state_hub
        self.memory = memory
        self.emergency = emergency or EmergencyController()
        self.config: BrainConfig = load_brain_config()
        self.llm = LlamaCppProvider()
        self._history: list[dict[str, str]] = []
        self._max_history_turns = 8

    def update_config(self, updates: dict[str, Any]) -> BrainConfig:
        current = self.config.to_dict()
        for k, v in updates.items():
            if k in current:
                current[k] = v
        self.config = save_brain_config(BrainConfig(**current))
        return self.config

    def status_dict(self) -> dict[str, Any]:
        return {
            "library_available": self.llm.is_library_available(),
            "model_installed": self.llm.is_model_installed(self.config),
            "model_loaded": self.llm.is_loaded(),
            "loaded_model": self.llm.loaded_model_name(),
            "installed_models": list_installed_llm_models(),
            "recommended_models": RECOMMENDED_MODELS,
            "config": self.config.to_dict(),
            "history_length": len(self._history),
        }

    def clear_history(self) -> None:
        self._history.clear()

    def unload_model(self) -> bool:
        return self.llm.unload()

    def maybe_unload_if_idle(self) -> bool:
        return self.llm.maybe_unload_if_idle(self.config.idle_unload_seconds)

    def _remember(self, role: str, content: str) -> None:
        self._history.append({"role": role, "content": content})
        max_msgs = self._max_history_turns * 2
        if len(self._history) > max_msgs:
            self._history = self._history[-max_msgs:]

    async def process_message(
        self,
        user_text: str,
        source: str = "text",
        on_ack: Callable[[str], Awaitable[None]] | None = None,
    ) -> dict[str, Any]:
        """Processa uma frase (voz ou texto), confirma entendimento e executa a ferramenta."""
        text = (user_text or "").strip()
        if not text:
            return {"ok": False, "reply": "Não ouvi nenhum comando, senhor.", "route": "empty"}

        await self.state_hub.set_status(
            JarvisStatus.THINKING,
            activity="Analisando solicitação",
            detail=f'"{text[:110]}"',
            source=source,
        )
        self._remember("user", text)

        # -1. Aprovação ou negação humana por voz/texto quando houver solicitação pendente
        pending_list = self.approvals.list_pending()
        if pending_list:
            norm_reply = re.sub(r"[^\w\s]", " ", text.lower())
            # Remove possível wake word dita junto ("jarvis eu autorizo") e espaços duplos
            norm_reply = re.sub(r"^(?:jarvis|jarves|jarvir|jarviz|jarvix|ok|okay|certo|ta|tá)\s+", "", norm_reply).strip()
            norm_reply = " ".join(norm_reply.split())
            approve_phrases = {
                "pode autorizar", "autorizar", "autorizo", "eu autorizo", "sim eu autorizo",
                "autorizado", "esta autorizado", "está autorizado", "confirmo", "confirma",
                "confirmar", "confirmado", "sim autoriza", "sim pode fazer", "pode fazer",
                "pode mandar", "pode enviar", "manda", "envia", "enviar", "manda sim",
                "pode mandar sim", "pode enviar sim", "sim pode mandar", "sim pode enviar",
                "pode ir", "manda bala", "sim", "claro", "positivo", "afirmativo", "aceito",
            }
            deny_phrases = {
                "cancela", "cancelar", "pode cancelar", "nega", "negar", "nao autorizo",
                "não autorizo", "eu nao autorizo", "eu não autorizo", "recusar", "aborta",
                "abortar", "nao", "não", "nao manda", "não manda", "nao envia", "não envia",
                "deixa quieto", "esquece", "negativo", "nao aceito", "não aceito",
            }
            # Matching tolerante: negação tem prioridade por segurança (ex.: "não autorizo" nunca aprova!)
            is_denied = (
                norm_reply in deny_phrases
                or bool(re.search(r"\b(?:n[aã]o\s+(?:autorizo|manda|mande|envia|envie|pode|quero|faz|faça)|cancel[ae]|abort[ae]|recus[ae]|neg[ae]|deixa\s+quieto|esquece)\b", norm_reply))
            )
            is_approved = (not is_denied) and (
                norm_reply in approve_phrases
                or bool(re.search(r"\b(?:autorizo|autorizado|confirmo|confirmado|pode\s+(?:autorizar|mandar|enviar|fazer|ir)|sim\s+(?:pode|autorizo|confirmo|manda|envia)|manda\s+sim|envia\s+sim|aceito)\b", norm_reply))
            )
            if is_approved:
                target_id = pending_list[0]["id"]
                req = self.approvals.pop(target_id)
                if req is not None:
                    self.registry.record_event("approval.approved", req.agent_id, {"action": req.action, "approval_id": req.id, "via": source})
                    await self.state_hub.broadcast({"type": "approvals", "approvals": self.approvals.list_pending()})
                    approved_params = dict(req.params)
                    approved_params["confirmed"] = True
                    res = await execute_brain_tool(
                        tool_name=next((k for k, v in TOOL_ACTION_MAP.items() if v == req.action), req.action),
                        params=approved_params,
                        agent_id=req.agent_id,
                        registry=self.registry,
                        approvals=self.approvals,
                        state_hub=self.state_hub,
                        description=req.description,
                        memory=self.memory,
                    )
                    approved_tool = next((k for k, v in TOOL_ACTION_MAP.items() if v == req.action), req.action)
                    reply = f"Autorização confirmada, senhor. {_summarize_tool_result_fast(approved_tool, res)}"
                    self._remember("assistant", reply)
                    if self.memory is not None:
                        res_data = res.get("data") or {}
                        effective_ok = bool(res.get("ok")) and res_data.get("sent", True) is not False
                        self.memory.log_history(
                            kind="approval",
                            source=source,
                            prompt=text,
                            response=reply,
                            tool=approved_tool,
                            ok=effective_ok,
                            error=None if effective_ok else str(res_data.get("message") or res.get("message", "")),
                        )
                    await self.state_hub.set_status(JarvisStatus.RESPONDING, activity=reply[:140], source=source, auto_idle_seconds=3.5)
                    return {"ok": True, "route": "voice_approval", "approved": True, "tool_result": res, "reply": reply}
            if is_denied:
                target_id = pending_list[0]["id"]
                req = self.approvals.pop(target_id)
                if req is not None:
                    self.registry.record_event("approval.denied", req.agent_id, {"action": req.action, "approval_id": req.id, "via": source})
                    await self.state_hub.broadcast({"type": "approvals", "approvals": self.approvals.list_pending()})
                    reply = f"Certo, senhor. Ação '{req.action}' cancelada."
                    self._remember("assistant", reply)
                    if self.memory is not None:
                        self.memory.log_history(
                            kind="approval",
                            source=source,
                            prompt=text,
                            response=reply,
                            tool=req.action,
                            ok=False,
                            error="Cancelado pelo usuário",
                        )
                    await self.state_hub.set_status(JarvisStatus.RESPONDING, activity=reply, source=source, auto_idle_seconds=3.0)
                    return {"ok": True, "route": "voice_approval", "approved": False, "reply": reply}

        # Filtro seletivo de memória: só guarda preferências/projetos/pedidos explícitos ("lembra que...")
        saved_memory = None
        if self.memory is not None:
            decision, saved_memory = self.memory.remember_if_important(text)
            if decision.should_store and decision.category == "explicit" and saved_memory is not None:
                reply = f"Certo, senhor. Vou lembrar disso: {saved_memory['value']}."
                self._remember("assistant", reply)
                self.memory.log_history("memory", source, text, reply, ok=True)
                await self.state_hub.set_status(
                    JarvisStatus.RESPONDING,
                    activity="Informação memorizada",
                    detail=saved_memory["value"][:120],
                    source=source,
                    auto_idle_seconds=3.0,
                )
                return {
                    "ok": True,
                    "route": "memory_store",
                    "memory_saved": saved_memory,
                    "reply": reply,
                }

        # 0. Execução autônoma com múltiplas etapas (ex.: "abre o spotify e aumenta o volume")
        if self.config.use_fast_router:
            steps = split_multi_step_command(text)
            if len(steps) >= 2:
                self.emergency.begin_task(text)
                executed: list[dict[str, Any]] = []
                summaries: list[str] = []
                try:
                    for idx, intent in enumerate(steps, start=1):
                        if self.emergency.is_cancelled():
                            summaries.append("Execução interrompida por emergência.")
                            break
                        step_ack = intent.ack_text or intent.reason
                        status_kind = JarvisStatus.SEARCHING if intent.tool == "web.search" else JarvisStatus.EXECUTING
                        await self.state_hub.set_status(
                            status_kind,
                            activity=f"Etapa {idx}/{len(steps)}: {step_ack}",
                            detail=f"Ferramenta: {intent.tool}",
                            source=source,
                        )
                        if idx == 1 and on_ack is not None:
                            try:
                                await on_ack(f"Ok, executando {len(steps)} etapas.")
                            except Exception:
                                pass
                        tool_res = await execute_brain_tool(
                            tool_name=intent.tool,
                            params=intent.params,
                            agent_id=self.config.default_agent_id,
                            registry=self.registry,
                            approvals=self.approvals,
                            state_hub=self.state_hub,
                            description=intent.reason,
                            memory=self.memory,
                        )
                        step_reply = _summarize_tool_result_fast(intent.tool, tool_res)
                        if tool_res.get("ok") and intent.tool in {
                            "pc.media",
                            "pc.open_spotify",
                            "pc.open_url",
                            "pc.open_folder",
                            "pc.open_app",
                            "pc.open_any_app",
                            "pc.shortcut",
                            "reminder.add",
                        }:
                            step_reply = step_ack
                        executed.append({"step": idx, "tool": intent.tool, "ok": bool(tool_res.get("ok")), "result": tool_res})
                        summaries.append(step_reply)
                        if tool_res.get("code") == ErrorCode.CONFIRMATION_REQUIRED.value:
                            break
                finally:
                    self.emergency.end_task()

                final_reply = " ".join(summaries)
                self._remember("assistant", final_reply)
                if self.memory is not None:
                    self.memory.log_history(
                        kind="multi_step",
                        source=source,
                        prompt=text,
                        response=final_reply,
                        tool=",".join(e["tool"] for e in executed),
                        ok=all(e["ok"] for e in executed),
                    )
                await self.state_hub.set_status(
                    JarvisStatus.RESPONDING,
                    activity=final_reply[:140],
                    detail=f"{len(executed)} etapas processadas",
                    source=source,
                    auto_idle_seconds=4.0,
                )
                return {
                    "ok": True,
                    "route": "multi_step",
                    "steps": executed,
                    "reply": final_reply,
                }

        # 1. Roteador rápido tolerante a erros/gírias para comandos claros (<5 ms)
        if self.config.use_fast_router:
            intent = match_fast_intent(text)
            if intent is not None:
                if intent.tool == "host.repeat_last":
                    last_assistant = next(
                        (m["content"] for m in reversed(self._history[:-1]) if m.get("role") == "assistant"),
                        "Ainda não respondi nada antes disso, senhor.",
                    )
                    self._remember("assistant", last_assistant)
                    await self.state_hub.set_status(
                        JarvisStatus.RESPONDING,
                        activity=last_assistant[:140],
                        detail="Repetindo última resposta",
                        source=source,
                        auto_idle_seconds=3.5,
                    )
                    return {"ok": True, "route": "repeat_last", "tool": intent.tool, "reply": last_assistant}
                ack = intent.ack_text or f"Ok, {intent.reason.lower()}."
                active_status = JarvisStatus.SEARCHING if intent.tool == "web.search" else JarvisStatus.EXECUTING
                await self.state_hub.set_status(
                    active_status,
                    activity=ack,
                    detail=f"Ferramenta: {intent.tool}",
                    source=source,
                )
                if on_ack is not None:
                    try:
                        await on_ack(ack)
                    except Exception:
                        pass
                tool_res = await execute_brain_tool(
                    tool_name=intent.tool,
                    params=intent.params,
                    agent_id=self.config.default_agent_id,
                    registry=self.registry,
                    approvals=self.approvals,
                    state_hub=self.state_hub,
                    description=intent.reason,
                    memory=self.memory,
                )
                reply = _summarize_tool_result_fast(intent.tool, tool_res)
                if tool_res.get("ok") and intent.tool in {
                    "pc.media",
                    "pc.open_url",
                    "pc.open_folder",
                    "pc.open_app",
                    "pc.open_any_app",
                    "pc.shortcut",
                    "pc.batch_run",
                    "reminder.add",
                }:
                    reply = ack
                elif tool_res.get("ok") and intent.tool == "pc.open_spotify" and (tool_res.get("data") or {}).get("mode") != "api":
                    reply = ack
                self._remember("assistant", reply)
                if self.memory is not None:
                    if intent.tool == "web.search" and tool_res.get("ok"):
                        wdata = tool_res.get("data") or {}
                        self.memory.log_research(
                            query=wdata.get("query", text),
                            summary=wdata.get("summary", reply),
                            sources=wdata.get("sources") or [],
                        )
                    effective_ok = bool(tool_res.get("ok"))
                    if intent.tool == "pc.discord" and (tool_res.get("data") or {}).get("ok") is False:
                        effective_ok = False
                    self.memory.log_history(
                        kind="research" if intent.tool == "web.search" else "command",
                        source=source,
                        prompt=text,
                        response=reply,
                        tool=intent.tool,
                        ok=effective_ok,
                        error=None if effective_ok else str((tool_res.get("data") or {}).get("message") or tool_res.get("message", "")),
                    )
                await self.state_hub.set_status(
                    JarvisStatus.RESPONDING,
                    activity=reply,
                    detail=intent.reason,
                    source=source,
                    auto_idle_seconds=3.5,
                )
                return {
                    "ok": True,
                    "route": "fast_router",
                    "tool": intent.tool,
                    "ack": ack,
                    "tool_result": tool_res,
                    "reply": reply,
                }

        # 2. Inferência real no LLM local (se biblioteca + modelo GGUF estiverem disponíveis)
        if not self.llm.is_library_available() or not self.llm.is_model_installed(self.config):
            reply = (
                "Entendi o texto, senhor, mas o modelo de IA local (Qwen2.5 GGUF) ainda não está instalado "
                "para conversas livres. Você já pode usar comandos naturais como tocar música, aumentar volume, "
                "abrir YouTube ou consultar o PC. Para instalar o modelo, execute scripts/download_llm_model.py."
            )
            self._remember("assistant", reply)
            await self.state_hub.set_status(
                JarvisStatus.RESPONDING,
                activity="Modelo local não instalado",
                detail="Execute scripts/download_llm_model.py",
                source=source,
                auto_idle_seconds=4.0,
            )
            return {"ok": True, "route": "fallback_no_model", "reply": reply}

        # 2. Loop ReAct (até 3 passos) no LLM local
        system_content = SYSTEM_PROMPT
        if self.memory is not None:
            relevant = self.memory.search_relevant_memories(text, limit=5)
            if relevant:
                lines = "\n".join(f"- [{m['category']}] {m['value']}" for m in relevant)
                system_content = f"{SYSTEM_PROMPT}\n\nMEMÓRIAS RELEVANTES DO USUÁRIO:\n{lines}\n"

        working_messages = [{"role": "system", "content": system_content}, *self._history]
        max_react_steps = 3
        last_tool_name: str | None = None
        last_tool_res: dict[str, Any] | None = None

        for step_idx in range(1, max_react_steps + 1):
            try:
                raw_reply = await asyncio.to_thread(self.llm.chat, working_messages, self.config)
            except Exception as exc:
                logger.exception("Erro na inferência local do LLM: %s", exc)
                reply = f"Tive uma falha no processamento local de IA: {exc}"
                await self.state_hub.set_status(
                    JarvisStatus.RESPONDING,
                    activity="Erro no cérebro local",
                    detail=str(exc),
                    source=source,
                    auto_idle_seconds=4.0,
                )
                return {"ok": False, "route": "llm_error", "reply": reply}

            tool_call = _extract_json_tool_call(raw_reply)
            if tool_call is None:
                clean_reply = (raw_reply or "").strip()
                if not clean_reply:
                    clean_reply = (
                        f"Não entendi bem \"{text[:60]}\", senhor. "
                        "Pode reformular ou dizer 'pesquisa ...' para eu buscar na internet?"
                    )
                self._remember("assistant", clean_reply)
                if self.memory is not None:
                    self.memory.log_history(
                        kind="llm_tool" if last_tool_name is not None else "chat",
                        source=source,
                        prompt=text,
                        response=clean_reply,
                        tool=last_tool_name,
                        ok=True if last_tool_res is None else bool(last_tool_res.get("ok", True)),
                    )
                await self.state_hub.set_status(
                    JarvisStatus.RESPONDING,
                    activity=clean_reply[:140],
                    detail="Resposta gerada localmente",
                    source=source,
                    auto_idle_seconds=4.0,
                )
                if last_tool_name is not None:
                    return {
                        "ok": True,
                        "route": "llm_tool",
                        "tool": last_tool_name,
                        "tool_result": last_tool_res,
                        "reply": clean_reply,
                    }
                return {"ok": True, "route": "llm_chat", "reply": clean_reply}

            tool_name = tool_call["tool"]
            params = tool_call["params"]
            thought = tool_call["thought"] or f"Executando {tool_name}"
            active_status = JarvisStatus.SEARCHING if tool_name == "web.search" else JarvisStatus.EXECUTING
            await self.state_hub.set_status(
                active_status,
                activity=thought,
                detail=f"Etapa {step_idx}/{max_react_steps} · {tool_name}",
                source=source,
            )
            tool_res = await execute_brain_tool(
                tool_name=tool_name,
                params=params,
                agent_id=self.config.default_agent_id,
                registry=self.registry,
                approvals=self.approvals,
                state_hub=self.state_hub,
                description=thought,
                memory=self.memory,
            )
            last_tool_name = tool_name
            last_tool_res = tool_res

            if tool_res.get("code") == ErrorCode.CONFIRMATION_REQUIRED.value:
                final_reply = _summarize_tool_result_fast(tool_name, tool_res)
                self._remember("assistant", final_reply)
                await self.state_hub.set_status(
                    JarvisStatus.RESPONDING,
                    activity=final_reply[:140],
                    detail=thought,
                    source=source,
                    auto_idle_seconds=4.0,
                )
                return {
                    "ok": True,
                    "route": "llm_tool",
                    "tool": tool_name,
                    "tool_result": tool_res,
                    "reply": final_reply,
                }

            working_messages.append({"role": "assistant", "content": raw_reply})
            working_messages.append({"role": "user", "content": build_tool_result_prompt(text, tool_name, tool_res)})

        fallback = _summarize_tool_result_fast(last_tool_name or "", last_tool_res or {"ok": True})
        self._remember("assistant", fallback)
        if self.memory is not None:
            self.memory.log_history(
                kind="llm_tool",
                source=source,
                prompt=text,
                response=fallback,
                tool=last_tool_name,
                ok=bool((last_tool_res or {}).get("ok", True)),
            )
        await self.state_hub.set_status(
            JarvisStatus.RESPONDING,
            activity=fallback[:140],
            source=source,
            auto_idle_seconds=4.0,
        )
        return {"ok": True, "route": "llm_tool", "tool": last_tool_name, "tool_result": last_tool_res, "reply": fallback}
