"""Roteador híbrido rápido e tolerante a linguagem informal / erros de transcrição PT-BR.

Resolve comandos óbvios em < 5 ms sem precisar esperar inferência CPU do LLM.
Tudo que for ambíguo, complexo ou conversacional segue para o modelo local (Qwen2.5).
"""

from __future__ import annotations

import os
import re
import unicodedata

DEFAULT_SPOTIFY_PLAYLIST = os.getenv("SPOTIFY_DEFAULT_PLAYLIST", "11.05").strip() or "11.05"
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Any
from urllib.parse import quote_plus


@dataclass(frozen=True)
class ToolIntent:
    tool: str
    params: dict[str, Any]
    reason: str
    ack_text: str = ""


def _strip_accents(text: str) -> str:
    nfkd = unicodedata.normalize("NFKD", text)
    return "".join(ch for ch in nfkd if not unicodedata.combining(ch))


def normalize_pt(text: str) -> str:
    clean = _strip_accents((text or "").lower().strip())
    clean = re.sub(r"[^\w\s.:/-]", " ", clean)
    return " ".join(clean.split())


def _extract_volume_steps(norm: str) -> int:
    match = re.search(r"\b(\d{1,2})\b", norm)
    if match:
        return max(1, min(10, int(match.group(1))))
    if any(w in norm for w in ("pouco", "pouquinho", "devagar", "leve")):
        return 2
    if any(w in norm for w in ("bastante", "muito", "bem mais", "no talo", "maximo")):
        return 6
    return 3


_SITE_SHORTCUTS: tuple[tuple[tuple[str, ...], str, str], ...] = (
    (("youtube", "you tube", "iutube"), "https://www.youtube.com", "YouTube"),
    (("spotify", "espotifai", "spotfy"), "https://open.spotify.com", "Spotify"),
    (("google", "gugou"), "https://www.google.com", "Google"),
    (("gmail", "meu email", "email"), "https://mail.google.com", "Gmail"),
    (("whatsapp web",), "https://web.whatsapp.com", "WhatsApp Web"),
    (("netflix",), "https://www.netflix.com", "Netflix"),
    (("prime video", "amazon prime"), "https://www.primevideo.com", "Prime Video"),
    (("disney plus", "disney"), "https://www.disneyplus.com", "Disney+"),
    (("globoplay",), "https://globoplay.globo.com", "Globoplay"),
    (("twitch",), "https://www.twitch.tv", "Twitch"),
    (("github",), "https://github.com", "GitHub"),
    (("instagram", "insta"), "https://www.instagram.com", "Instagram"),
    (("twitter",), "https://x.com", "X"),
    (("reddit",), "https://www.reddit.com", "Reddit"),
    (("chatgpt",), "https://chatgpt.com", "ChatGPT"),
    (("mercado livre", "mercadolivre"), "https://www.mercadolivre.com.br", "Mercado Livre"),
    (("amazon",), "https://www.amazon.com.br", "Amazon"),
    (("wikipedia",), "https://pt.wikipedia.org", "Wikipedia"),
    (("linkedin",), "https://www.linkedin.com", "LinkedIn"),
    (("notion",), "https://www.notion.so", "Notion"),
    (("google drive", "meu drive"), "https://drive.google.com", "Google Drive"),
)

_APP_ALIASES: tuple[tuple[tuple[str, ...], str, str], ...] = (
    (("bloco de notas", "notepad", "nota", "notas"), "notepad", "Bloco de Notas"),
    (("calculadora", "calc"), "calculator", "Calculadora"),
    (("explorador", "arquivos", "explorer"), "explorer", "Explorador de Arquivos"),
    (("edge", "navegador"), "edge", "Microsoft Edge"),
    (("paint", "desenho"), "paint", "Paint"),
)

_FOLDER_ALIASES: tuple[tuple[tuple[str, ...], str, str], ...] = (
    (("downloads", "download"), "downloads", "Downloads"),
    (("documentos", "documento", "documents"), "documents", "Documentos"),
    (("area de trabalho", "desktop"), "desktop", "Área de Trabalho"),
    (("pasta de musica", "minhas musicas", "musicas"), "music", "Músicas"),
    (("videos", "video"), "videos", "Vídeos"),
    (("imagens", "fotos", "pictures"), "pictures", "Imagens"),
)


def match_fast_intent(raw_text: str) -> ToolIntent | None:
    """Identifica intenções claras mesmo com gírias, diminutivos e erros leves de voz."""
    norm = normalize_pt(raw_text)
    if not norm:
        return None

    # 0. Lembretes por voz/texto (ex.: "me lembra daqui 10 minutos de beber agua")
    rem_match = re.search(
        r"\b(?:me\s+)?lembr[ae]\w*\s+(?:daqui(?:\s+a)?|em)\s+(\d{1,3})\s*(segundo|segundos|seg|minuto|minutos|min|hora|horas|h)\s+(?:de\s+|para\s+|que\s+)?(.+)$",
        norm,
    )
    if rem_match:
        amount = max(1, min(720, int(rem_match.group(1))))
        unit = rem_match.group(2)
        rem_text = rem_match.group(3).strip(" .!?")
        if rem_text:
            if unit.startswith("seg"):
                delta = timedelta(seconds=amount)
                unit_label = "segundos" if amount != 1 else "segundo"
            elif unit.startswith("min"):
                delta = timedelta(minutes=amount)
                unit_label = "minutos" if amount != 1 else "minuto"
            else:
                delta = timedelta(hours=amount)
                unit_label = "horas" if amount != 1 else "hora"
            due_iso = (datetime.now(timezone.utc) + delta).isoformat()
            return ToolIntent(
                "reminder.add",
                {"text": rem_text, "due_at_iso": due_iso},
                f"Agendar lembrete em {amount} {unit_label}",
                f"Ok, vou te lembrar em {amount} {unit_label} de {rem_text}.",
            )

    # 0.2. Utilitários instantâneos do Host (< 1 ms, sem esperar LLM!)
    if norm in {"repete", "repita", "fala de novo", "fale de novo", "nao entendi", "pode repetir", "repete ai"}:
        return ToolIntent("host.repeat_last", {}, "Repetir última resposta", "")
    if any(p in norm for p in ("modo jogo", "hora de jogar", "vamos jogar", "bora jogar")):
        return ToolIntent(
            "pc.batch_run",
            {
                "steps": [
                    {"action": "discord.control", "params": {"action": "join", "query": "Geral", "background": True}},
                    {"action": "app.open_any", "params": {"name": "Steam", "background": True}},
                ]
            },
            "Ativar Modo Jogo (Discord Geral + Steam)",
            "Ativando modo jogo, senhor. Conectando à call Geral do Discord e abrindo a Steam em segundo plano.",
        )
    if any(p in norm for p in ("modo filme", "hora do filme", "quero assistir filme", "bora assistir filme")):
        return ToolIntent(
            "pc.open_url",
            {"url": "https://www.netflix.com", "background": False},
            "Ativar Modo Filme (Netflix)",
            "Ativando modo filme, senhor. Abrindo a Netflix na tela.",
        )
    if any(p in norm for p in ("modo estudo", "modo foco", "modo trabalho", "hora de estudar")):
        return ToolIntent(
            "pc.batch_run",
            {
                "steps": [
                    {"action": "desktop.shortcut", "params": {"name": "show_desktop"}},
                    {"action": "browser.open_url", "params": {"url": "https://github.com", "background": True}},
                ]
            },
            "Ativar Modo Foco (área limpa + GitHub)",
            "Ativando modo foco, senhor. Limpando a tela e preparando seu ambiente.",
        )
    if any(p in norm for p in ("quais meus lembretes", "meus lembretes", "tenho algum lembrete", "lista os lembretes", "ver lembretes")):
        return ToolIntent("host.list_reminders", {}, "Listar lembretes pendentes", "")
    if any(p in norm for p in ("que horas sao", "que hora e", "me diz a hora", "me diga as horas", "que dia e hoje", "qual a data", "qual o dia de hoje", "que dia da semana")):
        return ToolIntent("host.time_date", {}, "Consultar hora e data atual", "")
    if any(p in norm for p in ("como ta o notebook", "como esta o notebook", "ram do notebook", "cpu do notebook", "status do notebook", "status do host", "saude do notebook")):
        return ToolIntent("host.health", {}, "Consultar RAM e CPU do Notebook", "")
    calc_match = re.search(
        r"\b(?:quanto\s+(?:[eé]|d[aá]|fica)|calcul[ae]|calcular)\s+(.+)$",
        (raw_text or "").lower().strip(),
    )
    if calc_match:
        expr = calc_match.group(1).strip(" .!?")
        if re.search(r"\d", expr) and re.search(r"(?:\+|-|\*|/|%|vezes|mais|menos|dividido|por cento|raiz|elevado)", expr):
            return ToolIntent("host.calc", {"expression": expr}, f"Calcular '{expr}'", "")
    if any(p in norm for p in ("previsao do tempo", "como ta o tempo", "como esta o tempo", "vai chover", "cotacao do dolar", "quanto ta o dolar", "quanto esta o dolar", "cotacao do euro", "quanto ta o bitcoin")):
        return ToolIntent("web.search", {"query": raw_text.strip()}, f"Pesquisar '{raw_text.strip()}'", "Deixa eu pesquisar isso para você.")

    # 1. Energia do PC (sempre passa por aprovação humana no Host quando crítico!)
    if any(p in norm for p in ("cancela o desligamento", "cancelar desligamento", "nao desliga", "cancela desligar")):
        return ToolIntent("pc.power", {"action": "cancel_shutdown"}, "Cancelar desligamento agendado", "Ok, cancelando o desligamento agendado.")
    if any(p in norm for p in ("desliga o pc", "desligar o pc", "desliga o computador", "desligar computador", "desligue o pc", "desliga ai")):
        return ToolIntent("pc.power", {"action": "shutdown"}, "Desligar o PC Principal (requer autorização)", "Certo, senhor. Preciso da sua autorização na tela para desligar o PC.")
    if any(p in norm for p in ("reinicia o pc", "reiniciar o pc", "reinicia o computador", "reiniciar computador", "restart no pc")):
        return ToolIntent("pc.power", {"action": "restart"}, "Reiniciar o PC Principal (requer autorização)", "Certo, senhor. Preciso da sua autorização na tela para reiniciar o PC.")
    if any(p in norm for p in ("suspende o pc", "suspender o pc", "coloca para dormir", "bota pra dormir", "modo descanso")):
        return ToolIntent("pc.power", {"action": "sleep"}, "Suspender o PC Principal (requer autorização)", "Certo, senhor. Preciso da sua autorização na tela para suspender o PC.")
    if any(p in norm for p in ("bloqueia o pc", "bloquear tela", "bloqueia a tela", "tranca o pc", "trava o pc")):
        return ToolIntent("pc.power", {"action": "lock"}, "Bloquear sessão do Windows", "Ok, bloqueando o PC Principal agora.")

    # 1.5. Discord Desktop (calls, mutar microfone, modo surdo, desconectar)
    # Normaliza erros comuns de transcrição PT-BR (Whisper/Vosk) para Discord, call, Geral e Good Game
    dc_norm = re.sub(r"\b(?:gud|gude|goode|goody|god|guit|gut)\s*game\b|\bgoodgame\b|\bgood\s+gain\b", "good game", norm)
    dc_norm = re.sub(r"\b(?:gerau|gerar|gerais|gerol|gerla)\b", "geral", dc_norm)
    dc_norm = re.sub(r"\b(?:calda|cal|caul|cau|kall|coal|calh|cow|calo|calou|koll|kawl)\b", "call", dc_norm)
    dc_norm = re.sub(r"\b(na|no|da|do|em|pra|para a|para o|nessa|dessa)\s+qual\b", r"\1 call", dc_norm)
    dc_norm = re.sub(r"\b(?:discorde|discode|discod|descode|discort|diskord)\b", "discord", dc_norm)

    if (
        any(
            p in dc_norm
            for p in (
                "desconecta do discord",
                "desconecte do discord",
                "desconectar do discord",
                "sai do discord",
                "saia do discord",
                "sair do discord",
                "sai da call",
                "saia da call",
                "sair da call",
                "sai da ligacao",
                "saia da ligacao",
                "sair da ligacao",
                "sai da chamada",
                "saia da chamada",
                "sair da chamada",
                "sai da sala",
                "saia da sala",
                "sai do canal",
                "saia do canal",
                "desconecta da call",
                "desconecte da call",
                "desconectar da call",
                "desconecta da ligacao",
                "desconecte da ligacao",
                "desconecta da chamada",
                "desconecte da chamada",
                "me desconecta",
                "me desconecte",
                "me tira da call",
                "me tire da call",
                "tira eu da call",
                "me tira da ligacao",
                "me tire da ligacao",
                "me tira da chamada",
                "desliga a call",
                "desligue a call",
                "desliga a ligacao",
                "desliga a chamada",
                "fecha a call",
                "encerra a call",
                "larga a call",
            )
        )
        or dc_norm in {"desconecta", "desconecte", "desconectar", "sair", "saia"}
    ):
        return ToolIntent("pc.discord", {"action": "disconnect"}, "Desconectar da call do Discord", "Ok, desconectando você da call no Discord.")

    if any(p in dc_norm for p in ("ensurdece", "ensurdecer", "modo surdo", "tira do surdo", "desmuta o audio do discord", "deafen", "me ensurdece")):
        return ToolIntent("pc.discord", {"action": "deafen"}, "Alternar modo surdo no Discord", "Ok, alternando o modo surdo no Discord.")

    if (
        re.search(
            r"\b(?:me|se|te)\s+(?:mut[ae]|desmut[ae]|muda)\b"
            r"|\b(?:mut[ae]|mutar|desmut[ae]|desmutar|silenci[ae]|ativ[ae]|desativ[ae]|lig[ae]|deslig[ae]|fech[ae]|abr[ae])\s+(?:o\s+|meu\s+)?(?:mic|microfone)\b"
            r"|\b(?:mut[ae]|mutar|desmut[ae]|desmutar)\s+(?:no\s+)?discord\b"
            r"|\b(?:tira|tirar|sai|sair)\s+(?:o\s+)?(?:meu\s+)?(?:mic\s+)?(?:do\s+)?mudo\b",
            dc_norm,
        )
        or dc_norm in {"muta", "mute", "mutar", "muta ai", "desmuta", "desmute", "desmutar", "desmuta ai"}
    ):
        return ToolIntent("pc.discord", {"action": "mute"}, "Alternar microfone no Discord", "Ok, alternando seu microfone no Discord.")

    _dc_join_verb = r"\b(?:coloc\w*|coloq\w*|colq\w*|conect\w*|entr\w*|bot\w*|poe|ponha|jog\w*|pux\w*|lev\w*|abre|abra|abrir)\b"
    _dc_has_join_verb = bool(re.search(_dc_join_verb, dc_norm))

    dc_join_match = re.search(
        _dc_join_verb + r".*?\b(?:na|no|em|pra|para a|para o)\s+(?:call|ligacao|chamada|canal|sala|voz)\s+(?:do|da|de\s+)?(.+)$",
        dc_norm,
    )
    if dc_join_match:
        raw_call = dc_join_match.group(1)
        # Remove palavras de ligação que quebram o Quick Switcher (Ctrl+K) do Discord
        call_name = re.sub(
            r"\b(?:do servidor|no servidor|do server|no server|servidor|server|no discord|do discord|discord|por favor|ai|la|de)\b",
            " ",
            raw_call,
        )
        call_name = " ".join(call_name.split()).strip(" .!?")
        if not call_name or ("geral" in call_name and "good game" in call_name) or call_name in {"geral", "good game"}:
            call_name = "Geral"
        return ToolIntent(
            "pc.discord",
            {"action": "join", "query": call_name, "background": True},
            f"Conectar na call '{call_name}' no Discord",
            f"Ok, conectando você na call {call_name} no Discord.",
        )

    # Qualquer verbo de entrar/colocar/conectar + alvo de call/ligação/Geral/Good Game -> call Geral (sem cair em música!)
    if _dc_has_join_verb and (
        re.search(r"\b(?:call|ligacao|chamada|geral|good game)\b", dc_norm)
        or (re.search(r"\bdiscord\b", dc_norm) and re.search(r"\b(?:voz|canal|sala|conecta\w*)\b", dc_norm))
    ):
        return ToolIntent(
            "pc.discord",
            {"action": "join", "query": "Geral", "background": True},
            "Conectar na call Geral do servidor Good Game",
            "Ok, conectando você na call Geral do servidor Good Game.",
        )

    # 1.7. WhatsApp Desktop — envio de mensagem (exige confirmação humana por voz ou tela!)
    # Formato 1: "manda mensagem [no whatsapp] para <contato> dizendo/falando <texto>"
    wa_msg = re.search(
        r"\b(?:mand[ae]|mandar|envi[ae]|enviar|escrev[ae]|escrever)\s+(?:uma\s+)?(?:mensagem|msg|texto|zap)\s+(?:no\s+(?:whatsapp|whats app|watsap|uatsap|zap|wpp)\s+)?(?:para|pra|pro|a)\s+(?:o\s+|a\s+|meu\s+|minha\s+)?(.+?)\s+(?:dizendo|falando|que|com o texto|escrito)\s+(.+)$",
        norm,
    )
    if wa_msg:
        contact = wa_msg.group(1).strip(" .!?,:")
        msg_text = wa_msg.group(2).strip(" .!?,:")
        if contact and msg_text:
            return ToolIntent(
                "pc.whatsapp_send",
                {"contact": contact, "text": msg_text},
                f"Enviar mensagem no WhatsApp para {contact}",
                f"Certo, senhor. Diga 'pode mandar' ou 'cancela' para enviar no WhatsApp para {contact}: {msg_text}.",
            )

    # Formato 2 (curto/natural): "manda um boa noite para a mamae", "mande oi pro joao no whatsapp"
    wa_short = re.search(
        r"\b(?:mand[ae]|mandar|envi[ae]|enviar)\s+(?:no\s+(?:whatsapp|whats app|watsap|uatsap|zap|wpp)\s+)?(?:um\s+|uma\s+)?(.+?)\s+(?:para|pra|pro)\s+(?:o\s+|a\s+|meu\s+|minha\s+)?(.+)$",
        norm,
    )
    if wa_short:
        raw_text = re.sub(r"\bno\s+(?:whatsapp|whats app|watsap|uatsap|zap|wpp)\b", "", wa_short.group(1)).strip(" .!?,:")
        raw_contact = re.sub(r"\bno\s+(?:whatsapp|whats app|watsap|uatsap|zap|wpp)\b", "", wa_short.group(2)).strip(" .!?,:")
        # Evita capturar comandos de mídia/vídeo ("manda ... para eu assistir")
        if (
            raw_text
            and raw_contact
            and not re.search(r"\b(?:eu\s+ver|eu\s+assistir|musica|video|playlist|site|app)\b", raw_contact)
            and raw_contact not in {"eu", "mim", "cima", "baixo", "tras", "frente", "lado"}
            and not raw_text.startswith(("mensagem", "msg"))
        ):
            return ToolIntent(
                "pc.whatsapp_send",
                {"contact": raw_contact, "text": raw_text},
                f"Enviar mensagem no WhatsApp para {raw_contact}",
                f"Certo, senhor. Diga 'pode mandar' ou 'cancela' para enviar no WhatsApp para {raw_contact}: {raw_text}.",
            )

    # 2. Mídia / música / volume (SEMPRE Spotify para música!)
    if any(p in norm for p in ("que musica ta tocando", "que musica esta tocando", "qual musica ta tocando", "qual musica esta tocando", "nome dessa musica")):
        return ToolIntent("spotify.current_track", {}, "Consultar música atual no Spotify", "Deixa eu ver o que está tocando.")

    vol_exact = re.search(r"\bvolume\s+(?:do\s+spotify\s+)?(?:em|para|no)\s+(\d{1,3})\s*%?\b", norm)
    if vol_exact:
        pct = max(0, min(100, int(vol_exact.group(1))))
        return ToolIntent("spotify.volume", {"percent": pct}, f"Ajustar volume do Spotify para {pct}%", f"Ok, ajustando o volume para {pct}%.")

    if "spotify" in norm and any(p in norm for p in ("abaixa", "diminui", "baixa", "reduz", "abaixar", "diminuir")):
        return ToolIntent("spotify.volume", {"delta": -15}, "Diminuir volume do Spotify", "Ok, abaixando o volume do Spotify.")

    if "spotify" in norm and any(p in norm for p in ("aumenta", "sobe", "ergue", "aumentar")):
        return ToolIntent("spotify.volume", {"delta": 15}, "Aumentar volume do Spotify", "Ok, aumentando o volume do Spotify.")

    if any(p in norm for p in ("aumenta", "sobe", "mais alto", "ergue", "aumentar")) and any(
        w in norm for w in ("volume", "som", "audio", "musica", "barulho", "ai")
    ):
        steps = _extract_volume_steps(norm)
        return ToolIntent("pc.media", {"action": "volume_up", "steps": steps}, f"Aumentar volume ({steps} níveis)", "Ok, aumentando o volume.")

    if any(p in norm for p in ("abaixa", "diminui", "baixa", "menos alto", "reduz", "abaixar", "diminuir")) and any(
        w in norm for w in ("volume", "som", "audio", "musica", "ai")
    ):
        steps = _extract_volume_steps(norm)
        return ToolIntent("pc.media", {"action": "volume_down", "steps": steps}, f"Diminuir volume ({steps} níveis)", "Ok, diminuindo o volume.")

    if any(p in norm for p in ("muta", "mudo", "silencia", "tira o som", "sem som", "mutar", "tira audio")):
        return ToolIntent("pc.media", {"action": "mute"}, "Alternar mudo no PC Principal", "Ok, alternando o modo mudo.")

    if any(p in norm for p in ("pula", "proxima", "passa essa", "troca a musica", "avanca", "outra musica", "pular")):
        return ToolIntent("pc.media", {"action": "next"}, "Avançar para a próxima música", "Ok, pulando para a próxima música.")

    if any(p in norm for p in ("volta a musica", "musica anterior", "anterior", "volta essa")):
        return ToolIntent("pc.media", {"action": "previous"}, "Voltar para a música anterior", "Ok, voltando para a música anterior.")

    if any(p in norm for p in ("pausa", "pause", "para a musica", "parar musica", "pausar")):
        return ToolIntent("pc.media", {"action": "play_pause"}, "Pausar/retomar reprodução", "Ok, pausando a reprodução.")

    # Ignora reclamações como "não tocou a música"
    is_music_complaint = any(p in norm for p in ("nao tocou", "nao abriu", "nao funcionou", "sem eu pedir", "nao pedi"))
    _explicit_play_cmd = norm in {"play", "da play", "dá play", "continua a musica", "retoma a musica", "continuar musica"}
    _music_regex = bool(
        re.search(
            r"\b(?:toca|toc[ae]|tocar|bota|botar|poe|por|coloca|colocar|quero ouvir|solta)\s+(?:a\s+|uma\s+|alguma\s+|o\s+)?(?:musica|musiquinha|som|playlist|faixa)\b"
            r"|\b(?:abre|abra|abrir|toca|tocar|bota|coloca|poe)\s+(?:a\s+|minha\s+)?playlist\b"
            r"|\b(?:solta o som|da play na musica|toca\s+.+\s+no\s+spotify)\b"
            r"|\b(?:toca|tocar|quero ouvir)\s+(?!video\b|videos\b|gameplay\b)[a-z0-9]",
            norm,
        )
    )
    if not is_music_complaint and (_explicit_play_cmd or _music_regex):
        # Regra do usuário: música SEMPRE no Spotify (tenta API oficial Premium primeiro, depois app Desktop)
        if re.search(r"\bplaylist\b", norm):
            pl_query = re.sub(r".*\bplaylist\b", "", norm).strip()
            pl_query = re.sub(r"\b(no|na|do|da|de|spotify|por favor|ai|minha)\b", "", pl_query).strip()
            pl_query = " ".join(pl_query.split())
            if not pl_query:
                pl_query = DEFAULT_SPOTIFY_PLAYLIST
            return ToolIntent(
                "pc.open_spotify",
                {"kind": "playlist", "query": pl_query},
                f"Tocar playlist {pl_query} no Spotify",
                f"Ok, tocando sua playlist {pl_query} no Spotify.",
            )
        # Só usa tecla Play/Pause se o usuário pediu especificamente para retomar/dar play
        if _explicit_play_cmd:
            return ToolIntent("pc.media", {"action": "play_pause"}, "Iniciar/retomar música no Spotify", "Ok, dando play na sua música.")

        query = re.sub(r"^.*?\b(?:toca|toc[ae]|tocar|bota|botar|poe|por|coloca|colocar|quero ouvir|solta)\b", "", norm).strip()
        # Remove SOMENTE prefixos/sufixos genéricos (preserva palavras dentro do nome da música!)
        query = re.sub(
            r"^(?:a|uma|alguma|o|um)?\s*(?:musica|musiquinha|som|faixa)\s*(?:chamada|do artista|da artista)?\s*",
            "",
            query,
        ).strip()
        query = re.sub(r"\s+(?:no|na|pelo|via)\s+spotify\b.*$", "", query).strip()
        query = re.sub(r"\s+(?:por favor|ai|pra mim|para mim)\s*$", "", query).strip()
        query = " ".join(query.split())
        if query in {"", "musica", "musiquinha", "som", "faixa", "uma", "um", "a", "o", "no spotify", "spotify"}:
            query = ""
        if query:
            return ToolIntent(
                "pc.open_spotify",
                {"kind": "search", "query": query},
                f"Buscar '{query}' no Spotify",
                f"Ok, buscando {query} no Spotify.",
            )
        return ToolIntent(
            "pc.open_spotify",
            {"kind": "playlist", "query": DEFAULT_SPOTIFY_PLAYLIST},
            f"Tocar playlist {DEFAULT_SPOTIFY_PLAYLIST} no Spotify",
            f"Ok, tocando sua playlist {DEFAULT_SPOTIFY_PLAYLIST} no Spotify.",
        )

    # Atalho direto para Spotify (somente com verbo explícito de abertura ou erro de corte exato "para o spotify"!)
    if not is_music_complaint and any(alias in norm for alias in ("spotify", "espotifai", "spotfy")) and len(norm.split()) <= 5:
        if re.search(r"\b(?:abre|abra|abrir|vai|entra)\b", norm) or norm in {"para o spotify", "para spotify"}:
            return ToolIntent(
                "pc.open_spotify",
                {"kind": "home"},
                "Abrir Spotify no PC Principal",
                "Ok, abrindo o Spotify.",
            )

    # Detecta se o usuário pediu explicitamente para VER na tela (primeiro plano)
    wants_visible = any(
        p in norm
        for p in ("para eu assistir", "pra eu assistir", "para eu ver", "pra eu ver", "na tela", "primeiro plano", "mostrar", "mostra", "assistir")
    )

    # Vídeo no YouTube (somente quando pedir VÍDEO explicitamente; música continua 100% Spotify!)
    if any(w in norm for w in ("video ", "videos ", "gameplay", "assistir")) and any(
        w in norm for w in ("coloque", "coloca", "bota", "poe", "abre", "abra", "procura", "pesquisa", "assiste", "assistir", "ver")
    ):
        # Regex não-gulosa para NÃO cortar o texto antes de "para eu assistir"
        cleaned_v = re.sub(r"^.*?\b(?:coloque|coloca|bota|poe|abre|abra|procura|pesquisa)\b", "", norm).strip()
        cleaned_v = re.sub(r"\b(?:para eu assistir|pra eu assistir|para eu ver|pra eu ver|no youtube|youtube|por favor|ai)\b", "", cleaned_v).strip()
        cleaned_v = re.sub(r"^(?:um|uma)\s+", "", cleaned_v).strip()
        cleaned_v = re.sub(r"\b(?:video|videos)\s+(?:de\s+|do\s+|da\s+)?", "", cleaned_v).strip()
        query = " ".join(cleaned_v.split())
        if query:
            return ToolIntent(
                "pc.open_url",
                {"url": f"https://www.youtube.com/results?search_query={quote_plus(query)}", "background": False},
                f"Abrir vídeo '{query}' no YouTube",
                f"Ok, abrindo {query} no YouTube para você assistir.",
            )

    # 3. Abrir sites, pastas, programas da allowlist OU QUALQUER app/jogo/site instalado!
    open_match = re.match(
        r"^(?:abre|abra|abrir|inicia|iniciar|entra no|entra na|acessa|vai no|vai na)\s+(?:o\s+|a\s+|os\s+|as\s+)?(.+)$",
        norm,
    )
    if open_match:
        target = open_match.group(1).strip()
        # Remove sufixo de visibilidade do nome do app/site
        target_clean = re.sub(
            r"\b(?:para eu assistir|pra eu assistir|para eu ver|pra eu ver|na tela|em primeiro plano|em segundo plano|no pc|por favor|ai)\b",
            "",
            target,
        ).strip()
        target_clean = " ".join(target_clean.split())

        if any(alias in target_clean for alias in ("spotify", "espotifai", "spotfy")):
            return ToolIntent(
                "pc.open_spotify",
                {"kind": "home", "background": not wants_visible},
                "Abrir Spotify no PC Principal",
                "Ok, abrindo o Spotify.",
            )

        # WhatsApp Desktop (não Web — exceto se o usuário pedir explicitamente "whatsapp web")
        if "whatsapp web" not in target_clean and any(
            alias in target_clean for alias in ("whatsapp", "whats app", "watsap", "uatsap", "zap", "wpp")
        ):
            return ToolIntent(
                "pc.open_any_app",
                {"name": "WhatsApp", "background": not wants_visible},
                "Abrir WhatsApp Desktop no PC Principal",
                "Ok, abrindo o WhatsApp.",
            )

        # Atalhos de sites conhecidos
        for aliases, url, label in _SITE_SHORTCUTS:
            if any(alias in target_clean for alias in aliases):
                is_visual_site = label in {"Netflix", "Prime Video", "Disney+", "Globoplay", "YouTube", "Twitch"}
                bg = False if (wants_visible or is_visual_site) else True
                return ToolIntent(
                    "pc.open_url",
                    {"url": url, "background": bg},
                    f"Abrir {label} no navegador do PC",
                    f"Ok, abrindo {label}.",
                )

        # Qualquer domínio digitado/falado (ex: "abre wikipedia.org", "abre site.com.br")
        domain_match = re.search(r"\b((?:https?://)?[a-z0-9-]+(?:\.[a-z0-9-]+)+(?:/[^\s]*)?)\b", target_clean)
        if domain_match:
            raw_domain = domain_match.group(1)
            url = raw_domain if raw_domain.startswith("http") else f"https://{raw_domain}"
            return ToolIntent(
                "pc.open_url",
                {"url": url, "background": not wants_visible},
                f"Abrir site {raw_domain} no navegador do PC",
                f"Ok, abrindo {raw_domain}.",
            )

        # Pastas conhecidas
        for aliases, folder_key, label in _FOLDER_ALIASES:
            if any(alias in target_clean for alias in aliases):
                return ToolIntent("pc.open_folder", {"folder": folder_key}, f"Abrir pasta {label} no PC", f"Ok, abrindo a pasta {label}.")

        # Programas da allowlist rápida
        for aliases, app_id, label in _APP_ALIASES:
            if any(alias in target_clean for alias in aliases):
                return ToolIntent(
                    "pc.open_app",
                    {"app_id": app_id, "background": not wants_visible},
                    f"Abrir {label} no PC Principal",
                    f"Ok, abrindo {label}.",
                )

        # Fallback universal: QUALQUER aplicativo ou jogo Steam instalado no PC Principal!
        if 2 <= len(target_clean) <= 50 and target_clean not in {"pc", "computador", "janela", "aba"}:
            return ToolIntent(
                "pc.open_any_app",
                {"name": target_clean, "background": not wants_visible},
                f"Abrir '{target_clean}' no PC Principal",
                f"Ok, abrindo {target_clean}.",
            )

    # 4. Fechar programas autorizados
    if any(p in norm for p in ("fecha ", "fechar ", "encerra ", "encerrar ")):
        for aliases, app_id, label in _APP_ALIASES:
            if any(alias in norm for alias in aliases):
                return ToolIntent("pc.close_app", {"app_id": app_id}, f"Fechar {label} no PC Principal", f"Entendido, solicitando fechamento de {label}.")

    # 5. Pesquisa web real (Etapa 6) vs abrir explicitamente no navegador
    open_google_match = re.match(r"^(?:pesquisa|pesquisar|procura|procurar|busca|buscar)\s+no\s+google\s+(.+)$", norm)
    if open_google_match and len(open_google_match.group(1).strip()) >= 2:
        topic = open_google_match.group(1).strip()
        return ToolIntent(
            "pc.open_url",
            {"url": f"https://www.google.com/search?q={quote_plus(topic)}"},
            f"Abrir pesquisa '{topic}' no Google",
            f"Ok, abrindo a pesquisa sobre {topic} no Google.",
        )

    search_match = re.match(
        r"^(?:pesquisa|pesquisar|procura|procurar|busca|buscar|investiga|me\s+diz\s+sobre|me\s+fala\s+sobre|fala\s+sobre|explica|explicar)\s+(?:sobre\s+|o\s+que\s+[eé]\s+)?(.+)$",
        norm,
    )
    if search_match and len(search_match.group(1).strip()) >= 2:
        topic = search_match.group(1).strip()
        return ToolIntent(
            "web.search",
            {"query": topic},
            f"Pesquisar '{topic}' na internet",
            f"Ok, pesquisando sobre {topic}.",
        )

    # Perguntas factuais por voz (MESMO SEM '?' no final, pois Whisper/Vosk raramente colocam pontuação!)
    _question_prefix = re.match(
        r"^(?:quem\s+(?:e|foi|sao|foram)|o\s+que\s+(?:e|sao|significa|aconteceu)|qual\s+(?:e|o|a|os|as|foi)|quais\s+sao|quando\s+(?:e|foi|aconteceu|nasceu|lancou|saiu)|onde\s+(?:fica|e|esta|foi|nasceu)|por\s*que\s+|como\s+funciona|quanto\s+custa|quantos?\s+)",
        norm,
    )
    _is_local_question = any(
        k in norm for k in ("pc", "computador", "notebook", "host", "lembrete", "horas", "dia e hoje", "janela", "monitor", "musica ta tocando", "musica esta tocando")
    )
    if (
        (_question_prefix is not None or raw_text.strip().endswith("?"))
        and len(norm.split()) >= 3
        and not _is_local_question
    ):
        return ToolIntent(
            "web.search",
            {"query": raw_text.strip()},
            f"Pesquisar resposta na internet: {raw_text.strip()}",
            "Ok, vou pesquisar isso para você.",
        )

    # 6. Informações do sistema / conexão
    if any(
        p in norm
        for p in (
            "como ta o pc",
            "status do pc",
            "memoria do pc",
            "ram do pc",
            "cpu do pc",
            "info do pc",
            "informacoes do pc",
            "espaco em disco",
        )
    ):
        return ToolIntent("pc.system_info", {}, "Consultar CPU, RAM e discos do PC Principal", "Ok, verificando o status do PC Principal.")

    if any(p in norm for p in ("pc ta conectado", "pc esta conectado", "ping no pc", "testa conexao", "latencia do pc")):
        return ToolIntent("pc.ping", {}, "Testar conectividade e latência do PC Principal", "Ok, testando a conexão com o PC Principal.")

    if any(p in norm for p in ("programas autorizados", "apps autorizados", "quais apps", "lista de apps")):
        return ToolIntent("pc.list_apps", {}, "Listar programas autorizados no PC Principal", "Ok, consultando os programas autorizados.")

    if any(p in norm for p in ("janelas abertas", "lista as janelas", "quais janelas")):
        return ToolIntent("pc.list_windows", {}, "Listar janelas abertas no PC Principal", "Ok, verificando as janelas abertas.")

    if any(p in norm for p in ("qual janela", "janela ativa", "o que ta aberto", "o que esta aberto na tela")):
        return ToolIntent("pc.active_window", {}, "Identificar janela ativa no PC Principal", "Ok, verificando a janela ativa.")

    if any(p in norm for p in ("quantos monitores", "lista monitores", "meus monitores")):
        return ToolIntent("pc.list_monitors", {}, "Listar monitores do PC Principal", "Ok, consultando seus monitores.")

    if any(p in norm for p in ("quais jogos", "meus jogos", "jogos instalados", "quais programas tenho", "programas instalados")):
        return ToolIntent("pc.discover_apps", {"limit": 50}, "Listar aplicativos e jogos instalados no PC Principal", "Ok, verificando seus aplicativos e jogos instalados.")

    if any(p in norm for p in ("o que ta no clipboard", "area de transferencia", "o que eu copiei")):
        return ToolIntent("pc.clipboard_get", {}, "Ler área de transferência do PC Principal", "Ok, lendo o texto copiado no PC.")

    # Atalhos seguros de desktop/navegador
    if any(p in norm for p in ("mostra a area de trabalho", "mostrar desktop", "esconde tudo")):
        return ToolIntent("pc.shortcut", {"name": "show_desktop"}, "Mostrar área de trabalho", "Ok, mostrando a área de trabalho.")
    if any(p in norm for p in ("minimiza tudo", "minimizar tudo")):
        return ToolIntent("pc.shortcut", {"name": "minimize_all"}, "Minimizar todas as janelas", "Ok, minimizando tudo.")
    if any(p in norm for p in ("tira um print", "tirar print", "captura de tela", "print screen")):
        return ToolIntent("pc.shortcut", {"name": "screenshot_snip"}, "Abrir captura de tela no PC", "Ok, abrindo a ferramenta de captura.")
    if any(p in norm for p in ("fecha a aba", "fechar aba", "fecha essa aba")):
        return ToolIntent("pc.shortcut", {"name": "close_tab"}, "Fechar aba atual no PC", "Ok, fechando a aba.")
    if any(p in norm for p in ("nova aba", "abre outra aba")):
        return ToolIntent("pc.shortcut", {"name": "new_tab"}, "Abrir nova aba no PC", "Ok, abrindo nova aba.")
    if any(p in norm for p in ("tela cheia", "fullscreen")):
        return ToolIntent("pc.shortcut", {"name": "fullscreen"}, "Alternar tela cheia no PC", "Ok, alternando tela cheia.")

    return None
