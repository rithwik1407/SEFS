"""Runtime configuration.

Settings are resolved in this order: explicit arguments > environment
variables (``SEFS_*``) > ``<root>/.sefs/settings.json`` > defaults.
All runtime state (database, journal, logs) lives in ``<root>/.sefs`` so a
workspace is self-contained and the watcher can ignore it.
"""

from __future__ import annotations

import json
import os
from dataclasses import asdict, dataclass, field, fields
from pathlib import Path

DATA_DIR_NAME = ".sefs"
SUPPORTED_EXTENSIONS = (".pdf", ".txt", ".md")


def default_root() -> Path:
    """A dedicated folder in the user's home, never the home folder itself."""
    return Path.home() / "SEFS Workspace"


@dataclass
class Settings:
    root: Path = field(default_factory=lambda: default_root())

    # Embeddings: "auto" uses sentence-transformers when installed, otherwise
    # the built-in LSA embedder (TF-IDF + SVD) which needs no downloads.
    embedder: str = "auto"
    model_name: str = "sentence-transformers/all-MiniLM-L6-v2"

    # Clustering
    # Min average cosine similarity to group documents. None = derive it from the
    # collection (background similarity + 1.25 std), which works for any embedder.
    similarity_threshold: float | None = None
    min_cluster_size: int = 2            # smaller groups go to the fallback folder
    hysteresis_margin: float = 0.05      # a file only changes folder if the new one is this much better
    fallback_folder: str = "Unsorted"

    # Behaviour
    auto_organize: bool = True           # physically move files after (re)clustering
    dry_run: bool = False                # plan moves but never touch the disk
    recluster_debounce_s: float = 2.0    # batch bursts of file events
    stability_wait_s: float = 1.0        # a file must be unchanged this long before processing
    reconcile_interval_s: float = 300.0  # periodic full scan to catch missed watcher events
    max_chars: int = 200_000             # cap extracted text per document
    chunk_size: int = 1200
    chunk_overlap: int = 200
    excluded_dirs: list[str] = field(default_factory=list)

    # API
    host: str = "127.0.0.1"
    port: int = 8765
    api_token: str | None = None

    def __post_init__(self) -> None:
        self.root = Path(self.root).expanduser().resolve()

    @property
    def data_dir(self) -> Path:
        return self.root / DATA_DIR_NAME

    @property
    def db_path(self) -> Path:
        return self.data_dir / "sefs.db"

    @property
    def settings_file(self) -> Path:
        return self.data_dir / "settings.json"

    def ensure_dirs(self) -> None:
        self.root.mkdir(parents=True, exist_ok=True)
        self.data_dir.mkdir(parents=True, exist_ok=True)

    # ---- persistence -------------------------------------------------
    PERSISTED = (
        "embedder", "model_name", "similarity_threshold", "min_cluster_size",
        "hysteresis_margin", "fallback_folder", "auto_organize", "dry_run",
        "recluster_debounce_s", "excluded_dirs",
    )

    def to_public_dict(self) -> dict:
        d = {k: v for k, v in asdict(self).items() if k != "api_token"}
        d["root"] = str(self.root)
        return d

    def save(self) -> None:
        self.ensure_dirs()
        payload = {k: getattr(self, k) for k in self.PERSISTED}
        self.settings_file.write_text(json.dumps(payload, indent=2), encoding="utf-8")

    def update(self, **changes) -> None:
        valid = {f.name for f in fields(self)}
        for key, value in changes.items():
            if key not in valid or key == "root":
                continue
            setattr(self, key, value)

    @classmethod
    def load(cls, root: str | Path | None = None, **overrides) -> "Settings":
        env_root = os.environ.get("SEFS_ROOT")
        settings = cls(root=Path(root or env_root or default_root()))
        if settings.settings_file.exists():
            try:
                stored = json.loads(settings.settings_file.read_text(encoding="utf-8"))
                settings.update(**{k: v for k, v in stored.items() if k in cls.PERSISTED})
            except (OSError, ValueError):
                pass
        env_map = {
            "SEFS_EMBEDDER": "embedder",
            "SEFS_MODEL": "model_name",
            "SEFS_PORT": "port",
            "SEFS_HOST": "host",
            "SEFS_API_TOKEN": "api_token",
            "SEFS_DRY_RUN": "dry_run",
        }
        for env, attr in env_map.items():
            if env in os.environ:
                raw = os.environ[env]
                current = getattr(settings, attr)
                if isinstance(current, bool):
                    value: object = raw.lower() in ("1", "true", "yes")
                elif isinstance(current, int):
                    value = int(raw)
                else:
                    value = raw
                setattr(settings, attr, value)
        settings.update(**overrides)
        return settings
