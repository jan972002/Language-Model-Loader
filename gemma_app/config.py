import json
import re
import sys
from dataclasses import asdict, dataclass, fields
from pathlib import Path

BASE_PROJECT_DIR = Path(r"C:\Users\jan97\Documents\Projekty\GEMMA_LLM")
GEMMA_DIR = BASE_PROJECT_DIR / "model"
BIN_DIR = BASE_PROJECT_DIR / "bin"
SETTINGS_FILE = BASE_PROJECT_DIR / "settings.json"

DEFAULT_CLI_PATH = BIN_DIR / "llama-mtmd-cli.exe"
DEFAULT_MODEL_PATH = GEMMA_DIR / "gemma-3-4b-it-UD-Q5_K_XL.gguf"
DEFAULT_MMPROJ_PATH = GEMMA_DIR / "mmproj-F16.gguf"
DEFAULT_SESSIONS_DIR = BASE_PROJECT_DIR / "sessions"
DEFAULT_TEMP_MEDIA_DIR = BASE_PROJECT_DIR / "tmp_media"
DEFAULT_OUTPUT_DIR = BASE_PROJECT_DIR / "outputs"


def _default_python_exe() -> Path:
    exe = Path(sys.executable)
    if exe.name.lower() == "pythonw.exe":
        cand = exe.with_name("python.exe")
        if cand.is_file():
            return cand
    return exe


DEFAULT_PYTHON_EXE = _default_python_exe()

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
class InferenceConfig:
    cli_path: Path = DEFAULT_CLI_PATH
    model_path: Path = DEFAULT_MODEL_PATH
    mmproj_path: Path = DEFAULT_MMPROJ_PATH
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
    system_prompt: str = (
        "Jesteś Gemma, pomocnym i konkretnym asystentem AI. Odpowiadaj naturalnie po polsku. "
        "Zwykłych odpowiedzi na pytania nie zamykaj w bloki ```text```. "
        "Bloków ```język ... ``` używaj wyłącznie dla kodu źródłowego albo gdy użytkownik "
        "wyraźnie poprosi o gotowy tekst do skopiowania (np. e-mail, referat, wiadomość). "
        "Gdy użytkownik załączy plik tekstowy/dokument między znacznikami "
        "=== POCZĄTEK PLIKU === i === KONIEC PLIKU ===, analizuj jego zawartość bezpośrednio."
    )

    def to_dict(self) -> dict:
        data = asdict(self)
        data["cli_path"] = str(self.cli_path)
        data["model_path"] = str(self.model_path)
        data["mmproj_path"] = str(self.mmproj_path)
        return data

    @classmethod
    def from_dict(cls, raw: dict) -> "InferenceConfig":
        allowed = {f.name for f in fields(cls)}
        cleaned = {k: v for k, v in raw.items() if k in allowed}
        for key in ("cli_path", "model_path", "mmproj_path"):
            if key in cleaned and str(cleaned[key]).strip():
                cleaned[key] = Path(str(cleaned[key]).strip())
            else:
                cleaned.pop(key, None)
        return cls(**cleaned)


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
    python_exe: Path = DEFAULT_PYTHON_EXE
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
        self.python_exe = Path(str(self.python_exe))
        self.output_dir = Path(str(self.output_dir))
        self.timeout_sec = max(5, int(self.timeout_sec))
        self.max_auto_steps = max(1, min(10, int(self.max_auto_steps)))
        self.max_stdout_chars = max(500, int(self.max_stdout_chars))
        self.max_output_files = max(1, int(self.max_output_files))
        self.max_file_write_bytes = max(10_000, int(self.max_file_write_bytes))

    def to_dict(self) -> dict:
        data = asdict(self)
        data["python_exe"] = str(self.python_exe)
        data["output_dir"] = str(self.output_dir)
        return data

    @classmethod
    def from_dict(cls, raw: dict) -> "PythonToolsConfig":
        allowed = {f.name for f in fields(cls)}
        cleaned = {k: v for k, v in raw.items() if k in allowed}
        for key in ("python_exe", "output_dir"):
            if key in cleaned and str(cleaned[key]).strip():
                cleaned[key] = Path(str(cleaned[key]).strip())
            else:
                cleaned.pop(key, None)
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
            return (
                InferenceConfig(),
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
            return (
                InferenceConfig(),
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