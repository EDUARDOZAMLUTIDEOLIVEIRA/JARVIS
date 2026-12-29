"""Configuração persistida do Cérebro (LLM local quantizado em CPU)."""

from __future__ import annotations

import json
from dataclasses import asdict, dataclass
from pathlib import Path

from host.core.config import PROJECT_ROOT

DEFAULT_BRAIN_CONFIG_PATH = PROJECT_ROOT / "host" / "data" / "brain_config.json"
DEFAULT_LLM_MODELS_DIR = PROJECT_ROOT / "host" / "models" / "llm"

RECOMMENDED_MODELS: dict[str, dict[str, str]] = {
    "1.5b": {
        "filename": "qwen2.5-1.5b-instruct-q4_k_m.gguf",
        "label": "Qwen2.5 1.5B Instruct Q4_K_M (~1.0 GB RAM — rápido em CPU)",
        "repo": "Qwen/Qwen2.5-1.5B-Instruct-GGUF",
    },
    "3b": {
        "filename": "qwen2.5-3b-instruct-q4_k_m.gguf",
        "label": "Qwen2.5 3B Instruct Q4_K_M (~2.0 GB RAM — mais inteligente)",
        "repo": "Qwen/Qwen2.5-3B-Instruct-GGUF",
    },
}


@dataclass
class BrainConfig:
    """Parâmetros de inferência otimizados para Intel i5-10210U + 8 GB RAM."""

    model_filename: str = RECOMMENDED_MODELS["1.5b"]["filename"]
    n_ctx: int = 1536
    n_threads: int = 4
    n_batch: int = 256
    n_ubatch: int = 128
    kv_cache_type: str = "q8_0"
    flash_attn: bool = True
    temperature: float = 0.3
    max_tokens: int = 140
    idle_unload_seconds: int = 180
    use_fast_router: bool = True
    default_agent_id: str = "pc-principal"

    def normalized(self) -> "BrainConfig":
        allowed_kv = {"f16", "q8_0", "q4_0"}
        kv = (self.kv_cache_type or "q8_0").strip().lower()
        return BrainConfig(
            model_filename=(self.model_filename or RECOMMENDED_MODELS["1.5b"]["filename"]).strip(),
            n_ctx=max(512, min(4096, int(self.n_ctx))),
            n_threads=max(1, min(8, int(self.n_threads))),
            n_batch=max(64, min(512, int(self.n_batch))),
            n_ubatch=max(64, min(512, int(self.n_ubatch))),
            kv_cache_type=kv if kv in allowed_kv else "q8_0",
            flash_attn=bool(self.flash_attn),
            temperature=round(max(0.0, min(1.2, float(self.temperature))), 2),
            max_tokens=max(64, min(1024, int(self.max_tokens))),
            idle_unload_seconds=max(0, min(3600, int(self.idle_unload_seconds))),
            use_fast_router=bool(self.use_fast_router),
            default_agent_id=(self.default_agent_id or "pc-principal").strip(),
        )

    def model_path(self, models_dir: Path = DEFAULT_LLM_MODELS_DIR) -> Path:
        return models_dir / self.model_filename

    def to_dict(self) -> dict:
        return asdict(self)


def load_brain_config(path: Path | None = None) -> BrainConfig:
    target = path or DEFAULT_BRAIN_CONFIG_PATH
    if not target.exists():
        return BrainConfig()
    try:
        raw = json.loads(target.read_text(encoding="utf-8"))
        if not isinstance(raw, dict):
            return BrainConfig()
        valid = BrainConfig.__dataclass_fields__.keys()
        return BrainConfig(**{k: v for k, v in raw.items() if k in valid}).normalized()
    except Exception:
        return BrainConfig()


def save_brain_config(config: BrainConfig, path: Path | None = None) -> BrainConfig:
    clean = config.normalized()
    target = path or DEFAULT_BRAIN_CONFIG_PATH
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(json.dumps(clean.to_dict(), indent=2, ensure_ascii=False), encoding="utf-8")
    return clean
