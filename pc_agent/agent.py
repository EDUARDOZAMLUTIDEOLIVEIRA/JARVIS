"""Agente leve do PC Principal: cliente WebSocket persistente com auth mútua e reconexão."""

from __future__ import annotations

import argparse
import asyncio
import logging
import platform
import random
import socket
import ssl
import sys
import time
from typing import Any

import websockets
from websockets.exceptions import ConnectionClosed

from pc_agent import AGENT_VERSION
from pc_agent.actions.registry import ActionError, ActionRegistry
from pc_agent.config import PROJECT_ROOT, AgentConfig, load_agent_config
from pc_agent.logging_setup import configure_agent_logging
from shared import (
    PROTOCOL_VERSION,
    ErrorCode,
    MessageType,
    ProtocolError,
    WSCloseCode,
    build_message,
    decode_message,
    encode_message,
    sign_client_auth,
    verify_server_auth,
)
from shared.runtime import pause_on_exit_if_interactive, write_env_values

logger = logging.getLogger("jarvis.agent.client")


def _build_ssl_context(config: AgentConfig) -> ssl.SSLContext | None:
    if not config.host_url.lower().startswith("wss://"):
        return None
    if config.tls_ca_cert_path:
        ca_path = config.resolve_path(config.tls_ca_cert_path)
        return ssl.create_default_context(cafile=str(ca_path))
    return ssl.create_default_context()


def _close_code(exc: ConnectionClosed) -> int | None:
    """Extrai o código de fechamento sem usar a propriedade depreciada ConnectionClosed.code."""
    if exc.rcvd is not None:
        return exc.rcvd.code
    if exc.sent is not None:
        return exc.sent.code
    return None


def _close_reason(exc: ConnectionClosed) -> str:
    if exc.rcvd is not None:
        return exc.rcvd.reason
    if exc.sent is not None:
        return exc.sent.reason
    return ""


class JarvisPCAgent:
    """Cliente persistente e ultraleve que conecta o PC Principal ao Notebook Host."""

    def __init__(self, config: AgentConfig) -> None:
        self.config = config
        self.registry = ActionRegistry(agent_id=config.agent_id, allowed_apps=config.allowed_apps)
        self.connected_event = asyncio.Event()
        self.stop_event = asyncio.Event()
        self.reconnect_attempts = 0
        self.current_ws: Any = None
        self._send_lock = asyncio.Lock()

    def _compute_backoff_delay(self, attempt: int) -> float:
        base = min(
            self.config.reconnect_initial_delay * (self.config.reconnect_backoff_factor ** max(0, attempt - 1)),
            self.config.reconnect_max_delay,
        )
        jitter = base * self.config.reconnect_jitter_ratio
        return max(0.05, base + random.uniform(-jitter, jitter))

    def _agent_metadata(self) -> dict[str, Any]:
        return {
            "agent_version": AGENT_VERSION,
            "hostname": socket.gethostname(),
            "platform": platform.system(),
            "platform_release": platform.release(),
            "allowed_actions": self.registry.allowed_actions(),
        }

    async def _send_msg(self, ws: Any, message: dict[str, Any]) -> None:
        raw = encode_message(message, max_bytes=self.config.max_message_bytes)
        async with self._send_lock:
            await ws.send(raw)

    async def _perform_mutual_auth(self, ws: Any) -> bool:
        """Executa autenticação mútua HMAC-SHA256 com o Host."""
        raw_challenge = await asyncio.wait_for(ws.recv(), timeout=self.config.auth_timeout_seconds)
        challenge_msg = decode_message(raw_challenge, max_bytes=self.config.max_message_bytes)
        if challenge_msg["type"] != MessageType.AUTH_CHALLENGE.value:
            logger.error("Esperado auth.challenge do Host, recebido: %s", challenge_msg["type"])
            return False

        nonce = str(challenge_msg["payload"].get("nonce", ""))
        if not nonce:
            logger.error("Nonce ausente no desafio do Host.")
            return False

        auth_ts = int(time.time())
        signature = sign_client_auth(
            token=self.config.shared_token,
            agent_id=self.config.agent_id,
            nonce=nonce,
            auth_timestamp=auth_ts,
            version=PROTOCOL_VERSION,
        )
        auth_resp = build_message(
            MessageType.AUTH_RESPONSE,
            payload={
                "agent_id": self.config.agent_id,
                "auth_timestamp": auth_ts,
                "signature": signature,
                "metadata": self._agent_metadata(),
            },
            msg_id=challenge_msg["id"],
        )
        await self._send_msg(ws, auth_resp)

        raw_ok = await asyncio.wait_for(ws.recv(), timeout=self.config.auth_timeout_seconds)
        ok_msg = decode_message(raw_ok, max_bytes=self.config.max_message_bytes)
        if ok_msg["type"] == MessageType.ERROR.value:
            logger.error(
                "Autenticação recusada pelo Host: %s (%s)",
                ok_msg["payload"].get("message"),
                ok_msg["payload"].get("code"),
            )
            return False

        if ok_msg["type"] != MessageType.AUTH_OK.value:
            logger.error("Resposta inesperada após auth.response: %s", ok_msg["type"])
            return False

        payload = ok_msg["payload"]
        server_ts = payload.get("server_timestamp")
        server_sig = str(payload.get("server_signature", ""))
        if not verify_server_auth(
            token=self.config.shared_token,
            agent_id=self.config.agent_id,
            nonce=nonce,
            server_timestamp=server_ts,
            signature=server_sig,
            version=PROTOCOL_VERSION,
        ):
            logger.critical(
                "Assinatura do Host INVÁLIDA! Possível servidor falso na rede local ou token divergente."
            )
            return False

        return True

    async def _handle_message(self, ws: Any, raw: str | bytes) -> None:
        try:
            msg = decode_message(raw, max_bytes=self.config.max_message_bytes)
        except ProtocolError as exc:
            logger.warning("Mensagem inválida recebida do Host: %s", exc.message)
            err = build_message(
                MessageType.ERROR,
                payload={"code": exc.code.value, "message": exc.message},
            )
            await self._send_msg(ws, err)
            return

        msg_type = msg["type"]
        msg_id = msg["id"]
        payload = msg["payload"]

        if msg_type == MessageType.PING.value:
            pong = build_message(
                MessageType.PONG,
                payload={"agent_id": self.config.agent_id, "echo": payload},
                msg_id=msg_id,
            )
            await self._send_msg(ws, pong)
            return

        if msg_type == MessageType.COMMAND.value:
            action = str(payload.get("action", "")).strip()
            params = payload.get("params", {})
            logger.info("Ação solicitada: %s (id=%s)", action, msg_id)
            try:
                data = await self.registry.execute(action, params)
                result = build_message(
                    MessageType.RESULT,
                    payload={"ok": True, "action": action, "data": data},
                    msg_id=msg_id,
                )
                logger.info("Ação concluída: %s (id=%s)", action, msg_id)
            except ActionError as exc:
                logger.warning("Ação bloqueada/inválida: %s -> %s (%s)", action, exc.code.value, exc.message)
                result = build_message(
                    MessageType.RESULT,
                    payload={"ok": False, "action": action, "code": exc.code.value, "message": exc.message},
                    msg_id=msg_id,
                )
            except Exception as exc:
                logger.exception("Erro ao executar ação '%s': %s", action, exc)
                result = build_message(
                    MessageType.RESULT,
                    payload={
                        "ok": False,
                        "action": action,
                        "code": ErrorCode.EXECUTION_ERROR.value,
                        "message": f"Erro interno ao executar '{action}': {exc}",
                    },
                    msg_id=msg_id,
                )
            await self._send_msg(ws, result)
            return

        logger.debug("Mensagem ignorada do tipo '%s'.", msg_type)

    async def _run_session(self) -> bool:
        """Executa uma sessão WebSocket. Retorna True se chegou a autenticar com sucesso."""
        ssl_ctx = _build_ssl_context(self.config)
        authenticated = False

        logger.info("Conectando ao Host JARVIS em %s (agent_id=%s)...", self.config.host_url, self.config.agent_id)
        async with websockets.connect(
            self.config.host_url,
            ssl=ssl_ctx,
            open_timeout=self.config.connect_timeout_seconds,
            max_size=self.config.max_message_bytes,
            ping_interval=None,  # Heartbeat controlado pela camada de aplicação (RTT explícito)
            close_timeout=5.0,
        ) as ws:
            self.current_ws = ws
            try:
                authenticated = await self._perform_mutual_auth(ws)
                if not authenticated:
                    await ws.close(code=WSCloseCode.UNAUTHORIZED, reason="Mutual auth failed")
                    return False

                self.connected_event.set()
                self.reconnect_attempts = 0
                logger.info("Conectado e autenticado mutuamente com o Host JARVIS.")

                while not self.stop_event.is_set():
                    recv_task = asyncio.create_task(ws.recv())
                    stop_task = asyncio.create_task(self.stop_event.wait())
                    done, pending = await asyncio.wait(
                        {recv_task, stop_task},
                        return_when=asyncio.FIRST_COMPLETED,
                    )
                    for task in pending:
                        task.cancel()
                        try:
                            await task
                        except asyncio.CancelledError:
                            pass

                    if stop_task in done and self.stop_event.is_set():
                        await ws.close(code=WSCloseCode.NORMAL_SHUTDOWN, reason="Agent stopping")
                        break

                    raw = recv_task.result()
                    await self._handle_message(ws, raw)
            finally:
                self.connected_event.clear()
                self.current_ws = None

        return authenticated

    async def run_forever(self) -> None:
        """Mantém conexão persistente com reconexão automática exponencial."""
        attempt = 0
        while not self.stop_event.is_set():
            try:
                was_authenticated = await self._run_session()
                if was_authenticated:
                    attempt = 0
            except ConnectionClosed as exc:
                code = _close_code(exc)
                reason = _close_reason(exc)
                if code == WSCloseCode.REPLACED_BY_NEW_SESSION:
                    logger.warning("Sessão substituída por outra conexão do mesmo agent_id.")
                elif code in (WSCloseCode.UNAUTHORIZED, WSCloseCode.FORBIDDEN_IP):
                    logger.error("Host encerrou conexão por segurança (code=%s, reason=%s).", code, reason)
                else:
                    logger.warning("Conexão encerrada (code=%s, reason=%s).", code, reason)
            except (OSError, asyncio.TimeoutError, ProtocolError) as exc:
                logger.warning("Falha na conexão com o Host: %s", exc)
            except Exception as exc:
                logger.exception("Erro inesperado no loop do PC Agent: %s", exc)

            if self.stop_event.is_set():
                break

            attempt += 1
            self.reconnect_attempts += 1
            delay = self._compute_backoff_delay(attempt)
            logger.info("Tentando reconectar em %.2fs (tentativa #%d)...", delay, attempt)
            try:
                await asyncio.wait_for(self.stop_event.wait(), timeout=delay)
            except asyncio.TimeoutError:
                pass

    def request_stop(self) -> None:
        self.stop_event.set()


def _normalize_host_url(raw_input: str) -> str:
    value = raw_input.strip()
    if not value:
        return "ws://127.0.0.1:8765/ws/agent"
    if value.startswith(("ws://", "wss://")):
        return value if "/ws/" in value else value.rstrip("/") + "/ws/agent"
    # Usuário informou apenas IP ou IP:porta
    if ":" in value:
        return f"ws://{value}/ws/agent"
    return f"ws://{value}:8765/ws/agent"


def _run_interactive_setup() -> None:
    env_path = PROJECT_ROOT / ".env"
    print("=" * 64)
    print(f"  JARVIS PC AGENT v{AGENT_VERSION} — CONFIGURACAO INICIAL")
    print("=" * 64)
    print("Este agente e ultraleve (sem IA, sem GPU, sem portas abertas).")
    print(f"As configuracoes serao salvas em: {env_path}\n")

    raw_host = input("IP ou endereco WebSocket do Notebook [127.0.0.1]: ").strip()
    host_url = _normalize_host_url(raw_host)

    token = ""
    while not token or token.startswith("TROQUE_ESTE_TOKEN"):
        token = input("Cole o JARVIS_SHARED_TOKEN exibido no Notebook: ").strip()
        if not token:
            print("  -> O token e obrigatorio para autenticar com seguranca.")

    raw_id = input("Identificador deste PC [pc-principal]: ").strip()
    agent_id = raw_id or "pc-principal"

    write_env_values(
        env_path,
        {
            "JARVIS_SHARED_TOKEN": token,
            "JARVIS_HOST_URL": host_url,
            "JARVIS_AGENT_ID": agent_id,
        },
    )
    print(f"\n[OK] Configuracao salva em {env_path}")
    print(f"     Destino : {host_url}")
    print(f"     Agent ID: {agent_id}")
    print("=" * 64 + "\n")


def _load_or_setup_agent_config(force_setup: bool, interactive: bool) -> AgentConfig:
    if force_setup:
        _run_interactive_setup()
        return load_agent_config(require_token=True)
    try:
        return load_agent_config(require_token=True)
    except RuntimeError:
        if not interactive or sys.stdin is None or not sys.stdin.isatty():
            raise
        _run_interactive_setup()
        return load_agent_config(require_token=True)


async def _async_main(config: AgentConfig) -> None:
    configure_agent_logging(
        level=config.log_level,
        log_dir=config.resolve_path(config.log_dir),
        max_bytes=config.log_max_bytes,
        backup_count=config.log_backup_count,
    )
    agent = JarvisPCAgent(config)
    print("=" * 64)
    print(f"  JARVIS PC AGENT v{AGENT_VERSION} (Protocolo v{PROTOCOL_VERSION})")
    print("=" * 64)
    print(f"  Conectando em : {config.host_url}")
    print(f"  Agent ID      : {config.agent_id}")
    print(f"  Pasta base    : {PROJECT_ROOT}")
    print("  Modo leve     : sem IA, sem GPU, zero portas abertas.")
    print("  Pressione Ctrl+C para encerrar.")
    print("=" * 64)
    logger.info(
        "Iniciando JARVIS PC Agent v%s (modo leve: sem IA, sem GPU, sem portas abertas).",
        AGENT_VERSION,
    )
    try:
        await agent.run_forever()
    except KeyboardInterrupt:
        agent.request_stop()
    finally:
        logger.info("JARVIS PC Agent encerrado.")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="JARVIS PC Agent (executor leve).")
    parser.add_argument("--version", action="store_true", help="Exibe a versao e sai.")
    parser.add_argument("--check", action="store_true", help="Valida configuracao e imports sem conectar.")
    parser.add_argument("--setup", action="store_true", help="Executa o assistente interativo de configuracao.")
    parser.add_argument("--no-pause", action="store_true", help="Nao pausa ao encerrar com erro.")
    args = parser.parse_args(argv)

    if args.version:
        print(f"JARVIS PC Agent v{AGENT_VERSION} (protocolo v{PROTOCOL_VERSION})")
        return 0

    try:
        config = _load_or_setup_agent_config(
            force_setup=args.setup,
            interactive=not args.check and not args.no_pause,
        )
        if args.check:
            agent = JarvisPCAgent(config)
            actions = ",".join(agent.registry.allowed_actions())
            print(f"CHECK_OK agent v={AGENT_VERSION} id={config.agent_id} actions={actions} base_dir={PROJECT_ROOT}")
            return 0

        asyncio.run(_async_main(config))
        return 0
    except KeyboardInterrupt:
        print("\nJARVIS PC Agent encerrado pelo usuario.")
        return 0
    except Exception as exc:
        print(f"\n[ERRO] Falha no JARVIS PC Agent: {exc}", file=sys.stderr)
        if not args.no_pause:
            pause_on_exit_if_interactive()
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
