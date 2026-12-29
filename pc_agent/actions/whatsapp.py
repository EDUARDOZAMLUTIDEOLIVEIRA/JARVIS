"""Envio seguro de mensagens no WhatsApp Desktop (Windows 11).

Utiliza exclusivamente o protocolo oficial `whatsapp://send?phone=<digitos>&text=<texto>`
(zero scraping, zero bot não-oficial, zero risco de banimento).
Exige confirmação explícita (`confirmed=True`) antes de enviar qualquer mensagem.
"""

from __future__ import annotations

import ctypes
import os
import platform
import re
import time
import unicodedata
from typing import Any
from urllib.parse import quote

from pc_agent.actions.apps import AppControlError
from shared.protocol import ErrorCode

KEYEVENTF_KEYUP = 0x0002
VK_RETURN = 0x0D


def _strip_accents(text: str) -> str:
    nfkd = unicodedata.normalize("NFKD", text or "")
    return "".join(ch for ch in nfkd if not unicodedata.combining(ch))


def _norm_key(text: str) -> str:
    clean = _strip_accents(text).lower().strip()
    return " ".join(re.sub(r"[^\w\s]", " ", clean).split())


def load_whatsapp_contacts() -> dict[str, str]:
    """Lê `WHATSAPP_CONTACTS=mae=5511999999999,joao=5511888888888` do ambiente."""
    raw = os.getenv("WHATSAPP_CONTACTS", "").strip()
    contacts: dict[str, str] = {}
    if not raw:
        return contacts
    for item in raw.split(","):
        if "=" not in item:
            continue
        name, phone = item.split("=", 1)
        key = _norm_key(name)
        digits = re.sub(r"\D", "", phone)
        if key and 10 <= len(digits) <= 15:
            contacts[key] = digits
    return contacts


def resolve_whatsapp_contact(contact: str) -> tuple[str, str] | None:
    """Resolve nome salvo em `WHATSAPP_CONTACTS` ou número bruto para `(label, digits)`."""
    raw = (contact or "").strip()
    if not raw:
        return None
    raw_digits = re.sub(r"\D", "", raw)
    if 10 <= len(raw_digits) <= 15 and not re.search(r"[a-zA-ZÀ-ÿ]", raw):
        return raw, raw_digits

    key = _norm_key(raw)
    contacts = load_whatsapp_contacts()
    if key in contacts:
        return raw, contacts[key]
    for saved_key, digits in contacts.items():
        if key in saved_key or saved_key in key:
            return saved_key, digits
    return None


def _mask_phone(digits: str) -> str:
    return f"***{digits[-4:]}" if len(digits) >= 4 else "****"


def _wait_for_whatsapp_focus(timeout: float = 5.0) -> bool:
    """Aguarda a janela do WhatsApp estar realmente em primeiro plano antes de enviar Enter."""
    try:
        import psutil
        import win32gui
        import win32process
    except ImportError:
        time.sleep(1.5)
        return True

    deadline = time.monotonic() + max(1.0, timeout)
    while time.monotonic() < deadline:
        try:
            fg = win32gui.GetForegroundWindow()
            if fg:
                title = (win32gui.GetWindowText(fg) or "").lower()
                _, pid = win32process.GetWindowThreadProcessId(fg)
                proc = psutil.Process(pid).name().lower()
                if "whatsapp" in proc or "whatsapp" in title:
                    # Pequena folga para o campo de texto terminar de receber o texto da URI
                    time.sleep(0.55)
                    return True
        except Exception:
            pass
        time.sleep(0.2)
    return False


def send_whatsapp_message(
    contact: str,
    text: str,
    confirmed: bool = False,
) -> dict[str, Any]:
    """Abre o WhatsApp Desktop com a mensagem preenchida e envia após confirmação explícita."""
    clean_text = (text or "").strip()[:1000]
    if not clean_text:
        raise AppControlError(ErrorCode.INVALID_PARAMS, "O texto da mensagem está vazio.")

    resolved = resolve_whatsapp_contact(contact)
    if resolved is None:
        raise AppControlError(
            ErrorCode.INVALID_PARAMS,
            (
                f"Contato '{contact}' não encontrado. Adicione no .env do PC Principal: "
                "WHATSAPP_CONTACTS=mae=5511999999999,joao=5511888888888"
            ),
        )

    display_name, digits = resolved
    masked = _mask_phone(digits)

    if not confirmed:
        raise AppControlError(
            ErrorCode.CONFIRMATION_REQUIRED,
            f"Confirmar envio no WhatsApp para {display_name} ({masked}): \"{clean_text}\"",
        )

    if platform.system() != "Windows":
        raise AppControlError(ErrorCode.EXECUTION_ERROR, "Envio pelo WhatsApp Desktop disponível apenas no Windows.")

    uri = f"whatsapp://send?phone={digits}&text={quote(clean_text, safe='')}"
    try:
        os.startfile(uri)  # type: ignore[attr-defined]  # noqa: S606 - URI oficial whatsapp://
    except OSError as exc:
        raise AppControlError(ErrorCode.EXECUTION_ERROR, f"Falha ao abrir WhatsApp Desktop: {exc}") from exc

    focused = _wait_for_whatsapp_focus(timeout=5.0)
    if not focused:
        return {
            "ok": True,
            "sent": False,
            "needs_manual_enter": True,
            "contact": display_name,
            "phone_masked": masked,
            "message": "Abri a conversa no WhatsApp com o texto preenchido, mas a janela não focou a tempo. Aperte Enter para enviar.",
        }

    user32 = ctypes.windll.user32
    user32.keybd_event(VK_RETURN, 0, 0, 0)
    time.sleep(0.03)
    user32.keybd_event(VK_RETURN, 0, KEYEVENTF_KEYUP, 0)

    return {
        "ok": True,
        "sent": True,
        "contact": display_name,
        "phone_masked": masked,
        "text_length": len(clean_text),
    }
