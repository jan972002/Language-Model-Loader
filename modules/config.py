import copy
import json
import re
import shutil
import sys
import uuid
from dataclasses import asdict, dataclass, field, fields
from pathlib import Path


def get_app_dir() -> Path:
    if getattr(sys, "frozen", False):
        return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parent.parent


BASE_PROJECT_DIR = get_app_dir()
GEMMA_DIR = BASE_PROJECT_DIR / "model"
BIN_DIR = BASE_PROJECT_DIR / "bin"
SETTINGS_FILE = BASE_PROJECT_DIR / "settings.json"

DEFAULT_CLI_PATH = BIN_DIR / "llama-mtmd-cli.exe"
DEFAULT_TEXT_CLI_PATH = BIN_DIR / "llama-cli.exe"
DEFAULT_MODEL_PATH = GEMMA_DIR / "gemma-3-4b-it-UD-Q5_K_XL.gguf"
DEFAULT_MMPROJ_PATH = GEMMA_DIR / "mmproj-F16.gguf"
DEFAULT_SESSIONS_DIR = BASE_PROJECT_DIR / "sessions"
DEFAULT_TEMP_MEDIA_DIR = BASE_PROJECT_DIR / "tmp_media"
DEFAULT_OUTPUT_DIR = BASE_PROJECT_DIR / "outputs"

DEFAULT_SYSTEM_PROMPT = (
    "Jesteś pomocnym i konkretnym asystentem AI. Odpowiadaj naturalnie po polsku. "
    "Zwykłych odpowiedzi na pytania nie zamykaj w bloki ```text```. "
    "Bloków ```język ... ``` używaj wyłącznie dla kodu źródłowego albo gdy użytkownik "
    "wyraźnie poprosi o gotowy tekst do skopiowania (np. e-mail, referat, wiadomość). "
    "Gdy użytkownik załączy plik tekstowy/dokument między znacznikami "
    "=== POCZĄTEK PLIKU === i === KONIEC PLIKU ===, analizuj jego zawartość bezpośrednio."
)


def _parse_opt_path(value: object) -> Path | None:
    s = str(value).strip() if value is not None else ""
    if not s or s == ".":
        return None
    return Path(s)


def is_self_executable(path: Path | None) -> bool:
    if path is None or not getattr(sys, "frozen", False):
        return False
    try:
        return path.resolve() == Path(sys.executable).resolve()
    except OSError:
        return False


def find_default_python_exe() -> Path | None:
    for rel in (Path("python") / "python.exe", Path("python_embed") / "python.exe"):
        cand = BASE_PROJECT_DIR / rel
        if cand.is_file():
            return cand

    if not getattr(sys, "frozen", False):
        exe = Path(sys.executable)
        if exe.name.lower() == "pythonw.exe":
            cand = exe.with_name("python.exe")
            if cand.is_file():
                return cand
        return exe

    for name in ("python", "python3"):
        found = shutil.which(name)
        if found:
            p = Path(found).resolve()
            if not is_self_executable(p):
                return p

    return None


DEFAULT_PYTHON_EXE = find_default_python_exe()

DEFAULT_IMAGE_EXTS: tuple[str, ...] = (
    ".png", ".jpg", ".jpeg", ".webp", ".bmp",
    ".gif", ".tif", ".tiff", ".ico", ".avif", ".heic", ".heif",
)

DEFAULT_TEXT_EXTS: tuple[str, ...] = (
    ".txt", ".md", ".markdown", ".rst", ".tex", ".log",
    ".ini", ".cfg", ".conf", ".env", ".toml", ".yaml", ".yml", ".properties",
    ".json", ".jsonl", ".ndjson", ".ipynb", ".csv", ".tsv",
    ".xml", ".html", ".htm", ".xhtml", ".mht", ".mhtml", ".svg",
    ".py", ".pyw", ".js", ".mjs", ".cjs", ".ts", ".tsx", ".jsx",
    ".css", ".scss", ".sass", ".less",
    ".c", ".h", ".cpp", ".hpp", ".cc", ".cs", ".java", ".kt", ".kts",
    ".go", ".rs", ".php", ".rb", ".pl", ".r", ".swift", ".dart",
    ".vue", ".svelte", ".astro", ".sql", ".graphql", ".proto",
    ".sh", ".bash", ".zsh", ".ps1", ".psm1", ".bat", ".cmd",
    ".reg", ".patch", ".diff", ".srt", ".vtt", ".sub", ".ics", ".vcf",
    ".pdf", ".docx", ".doc", ".xlsx", ".xlsm", ".xls", ".pptx",
    ".odt", ".ods", ".odp", ".rtf", ".epub", ".eml", ".msg",
    ".sqlite", ".sqlite3", ".db", ".zip", ".tar", ".tgz", ".gz",
    ".parquet", ".feather",
)

WEB_PROVIDERS: tuple[str, ...] = ("auto", "duckduckgo", "wikipedia", "searxng")

SESSIONS_DIR = DEFAULT_SESSIONS_DIR
TEMP_MEDIA_DIR = DEFAULT_TEMP_MEDIA_DIR
SUPPORTED_IMAGE_EXTS = set(DEFAULT_IMAGE_EXTS)
SUPPORTED_TEXT_EXTS = set(DEFAULT_TEXT_EXTS)
MAX_IMAGE_SIDE_PX = 1280
PDF_MAX_RENDER_PAGES = 3
MAX_FILE_READ_CHARS = 20_000_000
MAX_TEXT_FILE_CHARS = 12_000
MAX_HISTORY_CHARS = 6_000
MAX_TOTAL_PROMPT_CHARS = 30_000


def normalize_exts(value: object, fallback: tuple[str, ...]) -> list[str]:
    if isinstance(value, str):
        raw_items = re.split(r"[,;\s]+", value)
    elif isinstance(value, (list, tuple, set)):
        raw_items = [str(x) for x in value]
    else:
        return list(fallback)

    out: list[str] = []
    seen: set[str] = set()
    for item in raw_items:
        s = item.strip().lower()
        if not s:
            continue
        if s.startswith("*."):
            s = s[1:]
        elif not s.startswith("."):
            s = f".{s}"
        if s == "." or s in seen:
            continue
        seen.add(s)
        out.append(s)
    return out if out else list(fallback)


@dataclass
class ModelProfile:
    id: str = field(default_factory=lambda: uuid.uuid4().hex[:8])
    name: str = "Domyślny model"
    model_path: Path = DEFAULT_MODEL_PATH
    mmproj_path: Path | None = None
    cli_override_path: Path | None = None
    ngl: int = 99
    max_tokens: int = 2048
    ctx_size: int = 8192
    use_sampling_overrides: bool = True
    temperature: float = 0.7
    top_p: float = 0.9
    top_k: int = 40
    repeat_penalty: float = 1.1
    seed: int = -1
    threads: int = 0
    no_mmproj_offload: bool = False
    extra_args: str = ""
    system_prompt: str = DEFAULT_SYSTEM_PROMPT

    def __post_init__(self) -> None:
        self.id = str(self.id).strip() or uuid.uuid4().hex[:8]
        self.model_path = Path(str(self.model_path)) if str(self.model_path).strip() else DEFAULT_MODEL_PATH
        self.mmproj_path = _parse_opt_path(self.mmproj_path)
        self.cli_override_path = _parse_opt_path(self.cli_override_path)
        self.name = str(self.name).strip() or self.model_path.stem or "Model"

    @property
    def has_vision(self) -> bool:
        return self.mmproj_path is not None

    def to_dict(self) -> dict:
        data = asdict(self)
        data["model_path"] = str(self.model_path)
        data["mmproj_path"] = str(self.mmproj_path) if self.mmproj_path else ""
        data["cli_override_path"] = str(self.cli_override_path) if self.cli_override_path else ""
        return data

    @classmethod
    def from_dict(cls, raw: dict) -> "ModelProfile":
        allowed = {f.name for f in fields(cls)}
        cleaned = {k: v for k, v in raw.items() if k in allowed}
        if "model_path" in cleaned and str(cleaned["model_path"]).strip():
            cleaned["model_path"] = Path(str(cleaned["model_path"]).strip())
        else:
            cleaned.pop("model_path", None)
        if "mmproj_path" in raw:
            cleaned["mmproj_path"] = _parse_opt_path(raw.get("mmproj_path"))
        if "cli_override_path" in raw:
            cleaned["cli_override_path"] = _parse_opt_path(raw.get("cli_override_path"))
        return cls(**cleaned)


@dataclass
class InferenceConfig:
    cli_path: Path = DEFAULT_CLI_PATH
    text_cli_path: Path = DEFAULT_TEXT_CLI_PATH
    model_path: Path = DEFAULT_MODEL_PATH
    mmproj_path: Path | None = field(
        default_factory=lambda: DEFAULT_MMPROJ_PATH if DEFAULT_MMPROJ_PATH.is_file() else None
    )
    cli_override_path: Path | None = None
    display_name: str = ""
    ngl: int = 99
    max_tokens: int = 2048
    ctx_size: int = 8192
    use_sampling_overrides: bool = True
    temperature: float = 0.7
    top_p: float = 0.9
    top_k: int = 40
    repeat_penalty: float = 1.1
    seed: int = -1
    threads: int = 0
    history_messages: int = 10
    no_mmproj_offload: bool = False
    image_arg_flag: str = "--image"
    extra_args: str = ""
    system_prompt: str = DEFAULT_SYSTEM_PROMPT
    active_profile_id: str = ""
    profiles: list[ModelProfile] = field(default_factory=list)

    def __post_init__(self) -> None:
        self.cli_path = Path(str(self.cli_path))
        self.text_cli_path = Path(str(self.text_cli_path))
        self.model_path = Path(str(self.model_path))
        self.mmproj_path = _parse_opt_path(self.mmproj_path)
        self.cli_override_path = _parse_opt_path(self.cli_override_path)

    @property
    def active_label(self) -> str:
        if self.display_name.strip():
            return self.display_name.strip()
        stem = self.model_path.stem.strip() if str(self.model_path).strip() not in ("", ".") else ""
        return stem or "Model"

    @property
    def has_vision(self) -> bool:
        return self.mmproj_path is not None

    @property
    def effective_cli_path(self) -> Path:
        if self.cli_override_path is not None:
            return self.cli_override_path
        return self.cli_path if self.has_vision else self.text_cli_path

    @property
    def is_mtmd_cli(self) -> bool:
        return "mtmd" in self.effective_cli_path.name.lower()

    def ensure_profiles(self) -> None:
        if not self.profiles:
            pid = self.active_profile_id.strip() or "default"
            self.profiles = [
                ModelProfile(
                    id=pid,
                    name=self.active_label,
                    model_path=self.model_path,
                    mmproj_path=self.mmproj_path,
                    cli_override_path=self.cli_override_path,
                    ngl=self.ngl,
                    max_tokens=self.max_tokens,
                    ctx_size=self.ctx_size,
                    use_sampling_overrides=self.use_sampling_overrides,
                    temperature=self.temperature,
                    top_p=self.top_p,
                    top_k=self.top_k,
                    repeat_penalty=self.repeat_penalty,
                    seed=self.seed,
                    threads=self.threads,
                    no_mmproj_offload=self.no_mmproj_offload,
                    extra_args=self.extra_args,
                    system_prompt=self.system_prompt,
                )
            ]
            self.active_profile_id = pid
            self.display_name = self.profiles[0].name
            return

        if not any(p.id == self.active_profile_id for p in self.profiles):
            self.active_profile_id = self.profiles[0].id

    def apply_profile(self, profile_id: str) -> bool:
        self.ensure_profiles()
        prof = next((p for p in self.profiles if p.id == profile_id), None)
        if prof is None:
            return False
        self.active_profile_id = prof.id
        self.display_name = prof.name
        self.model_path = prof.model_path
        self.mmproj_path = prof.mmproj_path
        self.cli_override_path = prof.cli_override_path
        self.ngl = prof.ngl
        self.max_tokens = prof.max_tokens
        self.ctx_size = prof.ctx_size
        self.use_sampling_overrides = prof.use_sampling_overrides
        self.temperature = prof.temperature
        self.top_p = prof.top_p
        self.top_k = prof.top_k
        self.repeat_penalty = prof.repeat_penalty
        self.seed = prof.seed
        self.threads = prof.threads
        self.no_mmproj_offload = prof.no_mmproj_offload
        self.extra_args = prof.extra_args
        self.system_prompt = prof.system_prompt
        return True

    def clone(self) -> "InferenceConfig":
        return copy.deepcopy(self)

    def to_dict(self) -> dict:
        self.ensure_profiles()
        data = asdict(self)
        data["cli_path"] = str(self.cli_path)
        data["text_cli_path"] = str(self.text_cli_path)
        data["model_path"] = str(self.model_path)
        data["mmproj_path"] = str(self.mmproj_path) if self.mmproj_path else ""
        data["cli_override_path"] = str(self.cli_override_path) if self.cli_override_path else ""
        data["profiles"] = [p.to_dict() for p in self.profiles]
        return data

    @classmethod
    def from_dict(cls, raw: dict) -> "InferenceConfig":
        allowed = {f.name for f in fields(cls)} - {"profiles"}
        cleaned = {k: v for k, v in raw.items() if k in allowed}

        for key in ("cli_path", "text_cli_path", "model_path"):
            if key in cleaned and str(cleaned[key]).strip():
                cleaned[key] = Path(str(cleaned[key]).strip())
            else:
                cleaned.pop(key, None)

        if "mmproj_path" in raw:
            cleaned["mmproj_path"] = _parse_opt_path(raw.get("mmproj_path"))
        if "cli_override_path" in raw:
            cleaned["cli_override_path"] = _parse_opt_path(raw.get("cli_override_path"))

        raw_profiles = raw.get("profiles")
        parsed_profiles: list[ModelProfile] = []
        if isinstance(raw_profiles, list):
            for item in raw_profiles:
                if isinstance(item, dict):
                    parsed_profiles.append(ModelProfile.from_dict(item))
        cleaned["profiles"] = parsed_profiles

        cfg = cls(**cleaned)
        had_profiles = bool(parsed_profiles)
        cfg.ensure_profiles()
        if had_profiles:
            cfg.apply_profile(cfg.active_profile_id)
        return cfg


@dataclass
class AppearanceSettings:
    theme_name: str = "gemini_dark"
    accent_name: str = "blue"
    ui_font_family: str = "Segoe UI"
    ui_font_size: int = 13
    chat_font_size: int = 14
    code_font_family: str = "Cascadia Mono"
    code_font_size: int = 13
    chat_max_width: int = 960
    bubble_radius: int = 16
    bubble_compact: bool = False
    show_timestamps: bool = True
    syntax_highlight: bool = True
    wrap_code_lines: bool = False
    auto_scroll: bool = True
    show_sidebar: bool = True
    sidebar_width: int = 264
    window_width: int = 1280
    window_height: int = 840
    window_maximized: bool = False

    def to_dict(self) -> dict:
        return asdict(self)

    @classmethod
    def from_dict(cls, raw: dict) -> "AppearanceSettings":
        allowed = {f.name for f in fields(cls)}
        cleaned = {k: v for k, v in raw.items() if k in allowed}
        return cls(**cleaned)


@dataclass
class FilesAndLimitsConfig:
    sessions_dir: Path = DEFAULT_SESSIONS_DIR
    temp_media_dir: Path = DEFAULT_TEMP_MEDIA_DIR
    supported_image_exts: list[str] = None
    supported_text_exts: list[str] = None
    max_image_side_px: int = 1280
    pdf_max_render_pages: int = 3
    pdf_max_text_pages: int = 50
    pdf_min_text_chars_for_scan: int = 120
    max_file_read_chars: int = 20_000_000
    max_text_file_chars: int = 12_000
    max_history_chars: int = 6_000
    max_total_prompt_chars: int = 30_000
    max_raw_text_bytes: int = 2_000_000
    max_html_bytes: int = 20_000_000
    max_table_rows: int = 200
    max_table_cols: int = 32
    max_archive_entries: int = 200
    chars_per_token: float = 2.5
    tokens_per_image: int = 300

    def __post_init__(self) -> None:
        if self.supported_image_exts is None:
            self.supported_image_exts = list(DEFAULT_IMAGE_EXTS)
        else:
            self.supported_image_exts = normalize_exts(self.supported_image_exts, DEFAULT_IMAGE_EXTS)

        if self.supported_text_exts is None:
            self.supported_text_exts = list(DEFAULT_TEXT_EXTS)
        else:
            self.supported_text_exts = normalize_exts(self.supported_text_exts, DEFAULT_TEXT_EXTS)

        self.sessions_dir = Path(str(self.sessions_dir))
        self.temp_media_dir = Path(str(self.temp_media_dir))
        self.chars_per_token = max(0.5, float(self.chars_per_token))

    def to_dict(self) -> dict:
        data = asdict(self)
        data["sessions_dir"] = str(self.sessions_dir)
        data["temp_media_dir"] = str(self.temp_media_dir)
        return data

    @classmethod
    def from_dict(cls, raw: dict) -> "FilesAndLimitsConfig":
        allowed = {f.name for f in fields(cls)}
        cleaned = {k: v for k, v in raw.items() if k in allowed}
        for key in ("sessions_dir", "temp_media_dir"):
            if key in cleaned and str(cleaned[key]).strip():
                cleaned[key] = Path(str(cleaned[key]).strip())
            else:
                cleaned.pop(key, None)
        if "supported_image_exts" in cleaned:
            cleaned["supported_image_exts"] = normalize_exts(
                cleaned["supported_image_exts"], DEFAULT_IMAGE_EXTS
            )
        if "supported_text_exts" in cleaned:
            cleaned["supported_text_exts"] = normalize_exts(
                cleaned["supported_text_exts"], DEFAULT_TEXT_EXTS
            )
        return cls(**cleaned)


@dataclass
class PythonToolsConfig:
    enabled: bool = True
    python_exe: Path | None = field(default_factory=find_default_python_exe)
    output_dir: Path = DEFAULT_OUTPUT_DIR
    timeout_sec: int = 30
    auto_run: bool = False
    auto_save_files: bool = True
    auto_feedback: bool = True
    max_auto_steps: int = 2
    max_stdout_chars: int = 4000
    max_output_files: int = 20
    max_file_write_bytes: int = 2_000_000
    extra_instruction: str = ""

    def __post_init__(self) -> None:
        self.python_exe = _parse_opt_path(self.python_exe)
        if is_self_executable(self.python_exe):
            self.python_exe = find_default_python_exe()
        self.output_dir = Path(str(self.output_dir))
        self.timeout_sec = max(5, int(self.timeout_sec))
        self.max_auto_steps = max(1, min(10, int(self.max_auto_steps)))
        self.max_stdout_chars = max(500, int(self.max_stdout_chars))
        self.max_output_files = max(1, int(self.max_output_files))
        self.max_file_write_bytes = max(10_000, int(self.max_file_write_bytes))

    def to_dict(self) -> dict:
        data = asdict(self)
        data["python_exe"] = str(self.python_exe) if self.python_exe else ""
        data["output_dir"] = str(self.output_dir)
        return data

    @classmethod
    def from_dict(cls, raw: dict) -> "PythonToolsConfig":
        allowed = {f.name for f in fields(cls)}
        cleaned = {k: v for k, v in raw.items() if k in allowed}
        if "python_exe" in raw:
            cleaned["python_exe"] = _parse_opt_path(raw.get("python_exe"))
        if "output_dir" in cleaned and str(cleaned["output_dir"]).strip():
            cleaned["output_dir"] = Path(str(cleaned["output_dir"]).strip())
        else:
            cleaned.pop("output_dir", None)
        return cls(**cleaned)


@dataclass
class WebSearchConfig:
    enabled: bool = True
    provider: str = "auto"
    auto_run: bool = True
    auto_feedback: bool = True
    presearch_enabled: bool = False
    max_auto_steps: int = 2
    region: str = "pl-pl"
    max_results: int = 5
    fetch_top_pages: int = 1
    timeout_sec: int = 12
    max_fetch_bytes: int = 2_000_000
    max_page_chars: int = 3500
    max_total_chars: int = 8000
    searxng_url: str = ""
    extra_instruction: str = ""

    def __post_init__(self) -> None:
        prov = str(self.provider or "auto").strip().lower()
        self.provider = prov if prov in WEB_PROVIDERS else "auto"
        self.region = str(self.region or "").strip()
        self.searxng_url = str(self.searxng_url or "").strip()
        self.extra_instruction = str(self.extra_instruction or "").strip()
        self.max_auto_steps = max(1, min(10, int(self.max_auto_steps)))
        self.max_results = max(1, min(15, int(self.max_results)))
        self.fetch_top_pages = max(0, min(5, int(self.fetch_top_pages)))
        self.timeout_sec = max(3, min(60, int(self.timeout_sec)))
        self.max_fetch_bytes = max(10_000, int(self.max_fetch_bytes))
        self.max_page_chars = max(300, int(self.max_page_chars))
        self.max_total_chars = max(500, int(self.max_total_chars))

    def to_dict(self) -> dict:
        return asdict(self)

    @classmethod
    def from_dict(cls, raw: dict) -> "WebSearchConfig":
        allowed = {f.name for f in fields(cls)}
        cleaned = {k: v for k, v in raw.items() if k in allowed}
        return cls(**cleaned)


class SettingsManager:
    def __init__(self, path: Path = SETTINGS_FILE) -> None:
        self.path = path

    def load(
        self,
    ) -> tuple[
        InferenceConfig,
        AppearanceSettings,
        FilesAndLimitsConfig,
        PythonToolsConfig,
        WebSearchConfig,
    ]:
        if not self.path.is_file():
            cfg = InferenceConfig()
            cfg.ensure_profiles()
            return (
                cfg,
                AppearanceSettings(),
                FilesAndLimitsConfig(),
                PythonToolsConfig(),
                WebSearchConfig(),
            )
        try:
            raw = json.loads(self.path.read_text(encoding="utf-8"))
            cfg = InferenceConfig.from_dict(raw.get("inference", {}))
            app = AppearanceSettings.from_dict(raw.get("appearance", {}))
            files_cfg = FilesAndLimitsConfig.from_dict(raw.get("files", {}))
            py_cfg = PythonToolsConfig.from_dict(raw.get("python_tools", {}))
            web_cfg = WebSearchConfig.from_dict(raw.get("web_search", {}))
            return cfg, app, files_cfg, py_cfg, web_cfg
        except Exception:
            cfg = InferenceConfig()
            cfg.ensure_profiles()
            return (
                cfg,
                AppearanceSettings(),
                FilesAndLimitsConfig(),
                PythonToolsConfig(),
                WebSearchConfig(),
            )

    def save(
        self,
        cfg: InferenceConfig,
        app: AppearanceSettings,
        files_cfg: FilesAndLimitsConfig,
        py_cfg: PythonToolsConfig,
        web_cfg: WebSearchConfig,
    ) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        payload = {
            "inference": cfg.to_dict(),
            "appearance": app.to_dict(),
            "files": files_cfg.to_dict(),
            "python_tools": py_cfg.to_dict(),
            "web_search": web_cfg.to_dict(),
        }
        self.path.write_text(
            json.dumps(payload, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )

    def export_to(
        self,
        target: Path,
        cfg: InferenceConfig,
        app: AppearanceSettings,
        files_cfg: FilesAndLimitsConfig,
        py_cfg: PythonToolsConfig,
        web_cfg: WebSearchConfig,
    ) -> None:
        target.parent.mkdir(parents=True, exist_ok=True)
        payload = {
            "inference": cfg.to_dict(),
            "appearance": app.to_dict(),
            "files": files_cfg.to_dict(),
            "python_tools": py_cfg.to_dict(),
            "web_search": web_cfg.to_dict(),
        }
        target.write_text(
            json.dumps(payload, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )

    @staticmethod
    def import_from(
        source: Path,
    ) -> tuple[
        InferenceConfig,
        AppearanceSettings,
        FilesAndLimitsConfig,
        PythonToolsConfig,
        WebSearchConfig,
    ]:
        raw = json.loads(source.read_text(encoding="utf-8"))
        if not isinstance(raw, dict):
            raise ValueError("Plik ustawień musi zawierać obiekt JSON.")
        if not any(k in raw for k in ("inference", "appearance", "files", "python_tools", "web_search")):
            raise ValueError(
                "Brak wymaganych sekcji: inference / appearance / files / python_tools / web_search."
            )
        cfg = InferenceConfig.from_dict(raw.get("inference", {}))
        app = AppearanceSettings.from_dict(raw.get("appearance", {}))
        files_cfg = FilesAndLimitsConfig.from_dict(raw.get("files", {}))
        py_cfg = PythonToolsConfig.from_dict(raw.get("python_tools", {}))
        web_cfg = WebSearchConfig.from_dict(raw.get("web_search", {}))
        return cfg, app, files_cfg, py_cfg, web_cfg