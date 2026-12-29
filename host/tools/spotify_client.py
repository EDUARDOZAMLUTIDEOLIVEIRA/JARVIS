"""Integração oficial com a Spotify Web API (spotipy) — 100% no Notebook.

Permite:
- Tocar música, artista ou playlist exata pelo nome (requer Spotify Premium).
- Pausar, retomar, pular, voltar, ajustar volume exato (0-100%) e consultar faixa atual.
- Se não houver dispositivo Spotify ativo no momento, o chamador pode abrir o Spotify Desktop
  no PC Principal via `media.open_spotify` e tentar novamente.
"""

from __future__ import annotations

import logging
import os
from pathlib import Path
from typing import Any

from dotenv import load_dotenv

from host.core.config import PROJECT_ROOT

logger = logging.getLogger("jarvis.host.tools.spotify")

DEFAULT_REDIRECT_URI = "http://127.0.0.1:8888/callback"
DEFAULT_SCOPES = " ".join(
    [
        "user-read-playback-state",
        "user-modify-playback-state",
        "user-read-currently-playing",
        "playlist-read-private",
        "playlist-read-collaborative",
        "user-library-read",
    ]
)
DEFAULT_CACHE_PATH = PROJECT_ROOT / "host" / "data" / "spotify_cache.json"


class SpotifyService:
    """Wrapper seguro e lazy para controle oficial do Spotify via Web API."""

    def __init__(self, cache_path: Path = DEFAULT_CACHE_PATH) -> None:
        self.cache_path = cache_path
        self._client: Any = None

    def is_configured(self) -> bool:
        load_dotenv(PROJECT_ROOT / ".env", override=False)
        cid = os.getenv("SPOTIPY_CLIENT_ID", "").strip()
        secret = os.getenv("SPOTIPY_CLIENT_SECRET", "").strip()
        return bool(cid and secret and "COLE_AQUI" not in cid and "COLE_AQUI" not in secret)

    def _get_client(self) -> Any:
        if self._client is not None:
            return self._client
        if not self.is_configured():
            raise RuntimeError(
                "Credenciais do Spotify não configuradas no .env "
                "(SPOTIPY_CLIENT_ID e SPOTIPY_CLIENT_SECRET)."
            )
        import spotipy
        from spotipy.oauth2 import SpotifyOAuth

        self.cache_path.parent.mkdir(parents=True, exist_ok=True)
        auth_manager = SpotifyOAuth(
            client_id=os.getenv("SPOTIPY_CLIENT_ID", "").strip(),
            client_secret=os.getenv("SPOTIPY_CLIENT_SECRET", "").strip(),
            redirect_uri=os.getenv("SPOTIPY_REDIRECT_URI", DEFAULT_REDIRECT_URI).strip(),
            scope=DEFAULT_SCOPES,
            cache_path=str(self.cache_path),
            open_browser=True,
        )
        self._client = spotipy.Spotify(auth_manager=auth_manager)
        return self._client

    def _pick_device_id(self, sp: Any, preferred_name: str = "") -> str | None:
        devices_resp = sp.devices() or {}
        devices = devices_resp.get("devices") or []
        if not devices:
            return None
        if preferred_name:
            for d in devices:
                if preferred_name.lower() in str(d.get("name", "")).lower():
                    return str(d["id"])
        active = next((d for d in devices if d.get("is_active")), None)
        if active:
            return str(active["id"])
        return str(devices[0]["id"])

    def status(self) -> dict[str, Any]:
        return {
            "configured": self.is_configured(),
            "cached_token": self.cache_path.exists(),
            "redirect_uri": os.getenv("SPOTIPY_REDIRECT_URI", DEFAULT_REDIRECT_URI),
        }

    def play_query(self, query: str = "", kind: str = "track") -> dict[str, Any]:
        """Busca e inicia reprodução real no Spotify (música, playlist ou retomar)."""
        sp = self._get_client()
        device_id = self._pick_device_id(sp)
        if device_id is None:
            return {
                "ok": False,
                "needs_open_app": True,
                "message": "Nenhum dispositivo Spotify ativo encontrado. Vou abrir o Spotify primeiro.",
            }

        clean_q = (query or "").strip()
        mode = (kind or "track").strip().lower()

        if mode == "playlist":
            playlists = (sp.current_user_playlists(limit=30) or {}).get("items") or []
            chosen = None
            if clean_q:
                q_low = clean_q.lower()
                chosen = next(
                    (p for p in playlists if q_low in str(p.get("name", "")).lower()),
                    None,
                )
            if chosen is None and playlists and not clean_q:
                chosen = playlists[0]
            if chosen is not None:
                sp.start_playback(device_id=device_id, context_uri=chosen["uri"])
                return {
                    "ok": True,
                    "playing": chosen["name"],
                    "kind": "playlist",
                    "uri": chosen["uri"],
                }
            # fallback: busca playlist pública se não achou nas pessoais
            if clean_q:
                found = (sp.search(q=clean_q, type="playlist", limit=1) or {}).get("playlists", {}).get("items") or []
                if found:
                    pl = found[0]
                    sp.start_playback(device_id=device_id, context_uri=pl["uri"])
                    return {"ok": True, "playing": pl["name"], "kind": "playlist", "uri": pl["uri"]}
            return {"ok": False, "message": f"Não encontrei nenhuma playlist chamada '{clean_q}'."}

        if not clean_q:
            sp.start_playback(device_id=device_id)
            return {"ok": True, "playing": "reprodução atual", "kind": "resume"}

        results = sp.search(q=clean_q, type="track", limit=5, market="BR") or {}
        tracks = (results.get("tracks") or {}).get("items") or []
        if not tracks:
            return {"ok": False, "message": f"Não encontrei a música '{clean_q}' no Spotify."}

        q_low = clean_q.lower()
        q_tokens = set(q_low.split())

        def _score_track(t: dict[str, Any]) -> tuple[int, int, int]:
            title = str(t.get("name", "")).lower()
            artist_str = " ".join(str(a.get("name", "")).lower() for a in (t.get("artists") or []))
            full = f"{title} {artist_str}"
            exact = 2 if title == q_low else (1 if q_low in title or q_low in full else 0)
            overlap = sum(1 for tok in q_tokens if tok in full)
            popularity = int(t.get("popularity") or 0)
            return (exact, overlap, popularity)

        track = max(tracks, key=_score_track)
        artists = ", ".join(a.get("name", "") for a in (track.get("artists") or []))
        label = f"{track.get('name', clean_q)} — {artists}" if artists else str(track.get("name", clean_q))
        sp.start_playback(device_id=device_id, uris=[track["uri"]])
        return {"ok": True, "playing": label, "kind": "track", "uri": track["uri"]}

    def current_track(self) -> dict[str, Any]:
        sp = self._get_client()
        cur = sp.current_playback() or {}
        item = cur.get("item")
        if not item:
            return {"ok": True, "playing": False, "message": "Nenhuma música tocando no momento."}
        artists = ", ".join(a.get("name", "") for a in (item.get("artists") or []))
        return {
            "ok": True,
            "playing": bool(cur.get("is_playing")),
            "track": item.get("name", ""),
            "artists": artists,
            "message": f"{item.get('name', '')} — {artists}" if artists else str(item.get("name", "")),
        }

    def set_volume(self, percent: int) -> dict[str, Any]:
        sp = self._get_client()
        safe = max(0, min(100, int(percent)))
        device_id = self._pick_device_id(sp)
        if device_id is None:
            return {"ok": False, "needs_open_app": True, "message": "Nenhum dispositivo Spotify ativo."}
        sp.volume(safe, device_id=device_id)
        return {"ok": True, "volume": safe}

    def adjust_volume(self, delta_percent: int) -> dict[str, Any]:
        sp = self._get_client()
        devices = (sp.devices() or {}).get("devices") or []
        if not devices:
            return {"ok": False, "needs_open_app": True, "message": "Nenhum dispositivo Spotify ativo."}
        target = next((d for d in devices if d.get("is_active")), devices[0])
        current = int(target.get("volume_percent") if target.get("volume_percent") is not None else 50)
        new_vol = max(0, min(100, current + int(delta_percent)))
        sp.volume(new_vol, device_id=str(target["id"]))
        return {"ok": True, "volume": new_vol, "previous": current}
