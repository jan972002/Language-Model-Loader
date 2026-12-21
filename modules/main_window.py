import ctypes
import ctypes.wintypes
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

from PyQt5.QtCore import QEvent, QThread, Qt, QUrl
from PyQt5.QtGui import QColor, QDesktopServices, QFont, QKeySequence, QTextCursor, QIcon
from PyQt5.QtWidgets import (
    QApplication,
    QButtonGroup,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QFileDialog,
    QFrame,
    QHBoxLayout,
    QInputDialog,
    QLabel,
    QListWidgetItem,
    QMainWindow,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QScrollArea,
    QShortcut,
    QSizePolicy,
    QSplitter,
    QStackedWidget,
    QVBoxLayout,
    QWidget,

)

from .config import (
    AppearanceSettings,
    FilesAndLimitsConfig,
    InferenceConfig,
    PythonToolsConfig,
    SettingsManager,
    WebSearchConfig,
)
from .python_tools import (
    ExecutionReport,
    ToolAction,
    ToolExecutionWorker,
    extract_fallback_python_blocks,
    format_feedback_prompt,
    is_executable_ext,
    parse_tool_actions,
    save_direct_file,
)
from .runner import LlamaProcessRunner
from .settings_page import SettingsPage
from .storage import ChatMessage, Conversation, SessionStore
from .theme import build_qss, get_palette
from .web_search import WebAction, WebReport, WebSearchWorker, parse_web_actions
from .widgets import ChatViewport, ComposerBox, ConversationListWidget, ConfirmDialog, CustomTitleBar, TextInputDialog

_APP_WINDOW_TITLE = "LLM Desktop Launcher"
_QUANT_TAIL_RE = re.compile(
    r"[-_.]?(?:ud[-_])?(?:i?q[1-8](?:_[a-z0-9]+)*|bf16|fp16|f16|f32|fp32|mxfp4|fp8)$",
    re.IGNORECASE,
)
_SIZE_TAG_RE = re.compile(r"\b(\d+(?:\.\d+)?[bm])\b", re.IGNORECASE)
_INSTRUCT_TAIL_RE = re.compile(r"\s+\b(?:it|instruct|chat)\b$", re.IGNORECASE)
_MMPROJ_SKIP_TOKENS = {
    "mmproj", "model", "gguf", "f16", "f32", "bf16", "fp16", "fp32",
    "q4", "q5", "q6", "q8", "k", "m", "s", "l", "xl", "it", "instruct",
    "chat", "vision", "projector", "proj", "ud",
}


def _fmt_size(path: Path) -> str:
    try:
        n = path.stat().st_size
    except OSError:
        return ""
    if n < 1024:
        return f"{n} B"
    if n < 1024 * 1024:
        return f"{n / 1024:.1f} KB"
    return f"{n / (1024 * 1024):.1f} MB"


def _same_path(a: Path, b: Path) -> bool:
    try:
        return a.resolve() == b.resolve()
    except OSError:
        return str(a).strip().lower() == str(b).strip().lower()


def _pretty_model_name(model_path: Path) -> str:
    raw = (model_path.stem if model_path and str(model_path).strip() not in ("", ".") else "").strip()
    if not raw:
        return "Asystent"
    cleaned = _QUANT_TAIL_RE.sub("", raw).strip(" -_.")
    cleaned = re.sub(r"[-_]+", " ", cleaned)
    cleaned = re.sub(r"\s+", " ", cleaned).strip()
    cleaned = _INSTRUCT_TAIL_RE.sub("", cleaned).strip()
    if not cleaned:
        cleaned = raw
    cleaned = _SIZE_TAG_RE.sub(lambda m: m.group(1).upper(), cleaned)
    if cleaned == cleaned.lower():
        cleaned = cleaned[:1].upper() + cleaned[1:]
    if len(cleaned) > 34:
        cleaned = cleaned[:33].rstrip() + "…"
    return cleaned


def _family_tokens(path: Path) -> list[str]:
    stem = _QUANT_TAIL_RE.sub("", path.stem.lower())
    parts = re.split(r"[^a-z0-9]+", stem)
    return [tok for tok in parts if tok and tok not in _MMPROJ_SKIP_TOKENS]


def _discover_models(current_model: Path) -> list[Path]:
    found: list[Path] = []
    seen: set[str] = set()

    def _add(p: Path) -> None:
        try:
            key = str(p.resolve()).lower()
        except OSError:
            key = str(p).strip().lower()
        if key and key not in seen:
            seen.add(key)
            found.append(p)

    model_dir = current_model.parent if str(current_model).strip() not in ("", ".") else None
    if model_dir is not None and model_dir.is_dir():
        try:
            candidates = sorted(
                (
                    p for p in model_dir.iterdir()
                    if p.is_file()
                    and p.suffix.lower() == ".gguf"
                    and "mmproj" not in p.name.lower()
                ),
                key=lambda x: x.name.lower(),
            )
            for c in candidates:
                _add(c)
        except OSError:
            pass

    if str(current_model).strip() not in ("", "."):
        _add(current_model)
    return found


def _find_matching_mmproj(model_path: Path, current_mmproj: Path) -> Path | None:
    model_dir = model_path.parent
    if not model_dir.is_dir():
        return None
    try:
        mmprojs = sorted(
            (
                p for p in model_dir.iterdir()
                if p.is_file()
                and p.suffix.lower() == ".gguf"
                and "mmproj" in p.name.lower()
            ),
            key=lambda x: x.name.lower(),
        )
    except OSError:
        return None

    if not mmprojs:
        return None

    model_tokens = _family_tokens(model_path)
    if not model_tokens:
        return None
    primary = model_tokens[0]
    model_set = set(model_tokens)

    best_path: Path | None = None
    best_score = -1
    for cand in mmprojs:
        cand_tokens = _family_tokens(cand)
        if not cand_tokens or primary not in cand_tokens:
            continue
        score = len(model_set.intersection(cand_tokens)) * 10
        if _same_path(cand, current_mmproj):
            score += 1
        if score > best_score:
            best_score = score
            best_path = cand

    return best_path


class MainWindow(QMainWindow):
    _TAB_CHAT = 0
    _TAB_SETTINGS = 1
    _TAB_LOGS = 2

    def __init__(
        self,
        settings_mgr: SettingsManager,
        cfg: InferenceConfig,
        appearance: AppearanceSettings,
        files_cfg: FilesAndLimitsConfig,
        py_cfg: PythonToolsConfig,
        web_cfg: WebSearchConfig,
    ) -> None:
        super().__init__()
        self.setWindowTitle(_APP_WINDOW_TITLE)
        app_inst = QApplication.instance()
        app_icon = app_inst.windowIcon() if app_inst is not None else QIcon()
        if not app_icon.isNull():
            self.setWindowIcon(app_icon)
        self.setMinimumSize(720, 520)
        self.settings_mgr = settings_mgr
        self.cfg = cfg
        self.appearance = appearance
        self.files_cfg = files_cfg
        self.py_cfg = py_cfg
        self.web_cfg = web_cfg
        self.store = SessionStore(self.files_cfg.sessions_dir)
        self.runner = LlamaProcessRunner(self)

        self.setWindowFlags(self.windowFlags() | Qt.FramelessWindowHint)
        self._use_dwm_round = (
            sys.platform == "win32" and sys.getwindowsversion().build >= 22000
        )
        if not self._use_dwm_round:
            self.setAttribute(Qt.WA_TranslucentBackground, True)

        self._tool_worker: ToolExecutionWorker | None = None
        self._tool_conv_id: str | None = None
        self._pending_actions: list[ToolAction] = []
        self._fallback_actions: list[ToolAction] = []
        self._generated_files: list[Path] = []
        self._auto_steps_used = 0

        self._web_worker: WebSearchWorker | None = None
        self._web_conv_id: str | None = None
        self._web_pending_actions: list[WebAction] = []
        self._web_presearch_context: tuple[str, list[Path], list[Path]] | None = None
        self._web_sources: list[tuple[str, str]] = []
        self._web_auto_steps_used = 0
        self._retired_web_workers: list[QThread] = []

        self._shutting_down = False
        self._model_paths: list[Path] = []

        self._conversations: list[Conversation] = self.store.list_conversations()
        self.current_conv: Conversation | None = (
            self._conversations[0] if self._conversations else None
        )
        self._sync_app_font()
        self._build_ui()
        self._connect_signals()
        self._setup_shortcuts()
        self._refresh_model_selector()
        self._apply_model_branding()
        self._refresh_sidebar()
        self._load_conversation(self.current_conv)
        self._refresh_output_dir_count()
        self._update_web_toggle_btn()
        self._refresh_tool_panel()

        self.resize(max(720, appearance.window_width), max(520, appearance.window_height))
        if appearance.window_maximized:
            self.showMaximized()
        self._sync_window_chrome()
        self._apply_sidebar_visibility(appearance.show_sidebar)
        self._update_responsive_topbar()

    def _assistant_display_name(self) -> str:
        return _pretty_model_name(self.cfg.model_path)

    def _set_status(self, text: str) -> None:
        self.lbl_status.setText(text)
        self.lbl_status.setToolTip(text)

    def _sync_app_font(self) -> None:
        app_instance = QApplication.instance()
        if app_instance is not None:
            f = QFont(self.appearance.ui_font_family)
            f.setPixelSize(max(10, int(self.appearance.ui_font_size)))
            app_instance.setFont(f)

    def _toggle_maximize(self) -> None:
        if self.isMaximized():
            self.showNormal()
        else:
            self.showMaximized()

    def _apply_dwm_window_style(self) -> None:
        if not self._use_dwm_round:
            return
        try:
            hwnd = ctypes.wintypes.HWND(int(self.winId()))
            dwmapi = ctypes.windll.dwmapi
            dwmapi.DwmSetWindowAttribute.argtypes = [
                ctypes.wintypes.HWND,
                ctypes.wintypes.DWORD,
                ctypes.c_void_p,
                ctypes.wintypes.DWORD,
            ]
            dwmapi.DwmSetWindowAttribute.restype = ctypes.c_long

            pref = ctypes.c_int(2)
            dwmapi.DwmSetWindowAttribute(hwnd, 33, ctypes.byref(pref), ctypes.sizeof(pref))

            c = QColor(get_palette(self.appearance)["border_strong"])
            colorref = ctypes.c_uint32((c.blue() << 16) | (c.green() << 8) | c.red())
            dwmapi.DwmSetWindowAttribute(hwnd, 34, ctypes.byref(colorref), ctypes.sizeof(colorref))
        except Exception:
            pass

    def showEvent(self, event) -> None:
        super().showEvent(event)
        self._apply_dwm_window_style()

    def _sync_window_chrome(self) -> None:
        is_max = self.isMaximized()
        qss_round = (not self._use_dwm_round) and (not is_max)

        self.setProperty("qss_rounded", qss_round)
        if hasattr(self, "title_bar"):
            self.title_bar.set_maximized(is_max)

        if hasattr(self, "root_frame"):
            self.root_frame.setProperty("maximized", is_max)
            self.root_frame.setProperty("dwm_rounded", self._use_dwm_round)
            self.root_frame.setProperty("qss_rounded", qss_round)

            widgets: list[QWidget] = [self, self.root_frame]
            if hasattr(self, "title_bar"):
                widgets.extend([self.title_bar, self.title_bar.btn_close])
            if hasattr(self, "sidebar"):
                widgets.append(self.sidebar)
            if hasattr(self, "stack"):
                for i in range(self.stack.count()):
                    widgets.append(self.stack.widget(i))
            if hasattr(self, "settings_page"):
                footer = self.settings_page.findChild(QFrame, "SettingsFooter")
                if footer is not None:
                    widgets.append(footer)

            for w in widgets:
                w.style().unpolish(w)
                w.style().polish(w)
                w.update()

    def changeEvent(self, event) -> None:
        if event.type() == QEvent.WindowStateChange:
            self._sync_window_chrome()
        super().changeEvent(event)

    def nativeEvent(self, eventType, message):
        if sys.platform == "win32" and eventType == b"windows_generic_msg" and not self.isMaximized():
            msg = ctypes.wintypes.MSG.from_address(int(message))
            if msg.message == 0x0084 and msg.hWnd:
                rect = ctypes.wintypes.RECT()
                ctypes.windll.user32.GetWindowRect(ctypes.wintypes.HWND(msg.hWnd), ctypes.byref(rect))
                x = ctypes.c_short(msg.lParam & 0xFFFF).value
                y = ctypes.c_short((msg.lParam >> 16) & 0xFFFF).value
                b = max(6, int(6 * self.devicePixelRatioF()))

                on_left = rect.left <= x < rect.left + b
                on_right = rect.right - b <= x < rect.right
                on_top = rect.top <= y < rect.top + b
                on_bottom = rect.bottom - b <= y < rect.bottom

                if on_top and on_left:
                    return True, 13
                if on_top and on_right:
                    return True, 14
                if on_bottom and on_left:
                    return True, 16
                if on_bottom and on_right:
                    return True, 17
                if on_left:
                    return True, 10
                if on_right:
                    return True, 11
                if on_top:
                    return True, 12
                if on_bottom:
                    return True, 15
        return super().nativeEvent(eventType, message)

    def _is_busy(self) -> bool:
        return self.runner.is_running or self._tool_worker is not None or self._web_worker is not None

    def _build_ui(self) -> None:
        self.root_frame = QFrame(self)
        self.root_frame.setObjectName("WindowRoot")
        self.setCentralWidget(self.root_frame)

        root_layout = QVBoxLayout(self.root_frame)
        root_layout.setContentsMargins(0, 0, 0, 0)
        root_layout.setSpacing(0)

        self.title_bar = CustomTitleBar(_APP_WINDOW_TITLE, self.root_frame)
        self.title_bar.apply_theme(self.appearance)
        app_inst = QApplication.instance()
        if app_inst is not None and not app_inst.windowIcon().isNull():
            self.title_bar.set_icon(app_inst.windowIcon())
        root_layout.addWidget(self.title_bar)

        self.h_splitter = QSplitter(Qt.Horizontal)
        self.h_splitter.setChildrenCollapsible(False)

        self.sidebar = QFrame()
        self.sidebar.setObjectName("Sidebar")
        self.sidebar.setMinimumWidth(190)
        self.sidebar.setMaximumWidth(460)
        side_lay = QVBoxLayout(self.sidebar)
        side_lay.setContentsMargins(12, 14, 12, 12)
        side_lay.setSpacing(10)

        self.lbl_brand = QLabel("LLM · LOCAL")
        self.lbl_brand.setObjectName("AppBrand")
        side_lay.addWidget(self.lbl_brand)

        self.btn_new_chat = QPushButton("+  Nowy czat")
        self.btn_new_chat.setObjectName("NewChatBtn")
        self.btn_new_chat.setCursor(Qt.PointingHandCursor)
        side_lay.addWidget(self.btn_new_chat)

        self.conv_list = ConversationListWidget()
        self.conv_list.setObjectName("ConvList")
        self.conv_list.apply_theme(self.appearance)
        side_lay.addWidget(self.conv_list, 1)

        self.h_splitter.addWidget(self.sidebar)

        right_panel = QWidget()
        right_lay = QVBoxLayout(right_panel)
        right_lay.setContentsMargins(0, 0, 0, 0)
        right_lay.setSpacing(0)

        topbar = QFrame()
        topbar.setObjectName("TopBar")
        top_lay = QHBoxLayout(topbar)
        top_lay.setContentsMargins(16, 10, 16, 10)
        top_lay.setSpacing(10)

        self.btn_toggle_sidebar = QPushButton("☰")
        self.btn_toggle_sidebar.setObjectName("GhostBtn")
        self.btn_toggle_sidebar.setToolTip("Pokaż / ukryj listę rozmów (Ctrl+B)")
        self.btn_toggle_sidebar.setFixedWidth(36)
        self.btn_toggle_sidebar.setCursor(Qt.PointingHandCursor)
        top_lay.addWidget(self.btn_toggle_sidebar)

        self.lbl_title = QLabel("Nowy czat")
        self.lbl_title.setObjectName("HeaderTitle")
        self.lbl_title.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        self.lbl_title.setMinimumWidth(0)
        top_lay.addWidget(self.lbl_title, 1)

        self.combo_model = QComboBox()
        self.combo_model.setObjectName("ModelSelector")
        self.combo_model.setCursor(Qt.PointingHandCursor)
        self.combo_model.setSizeAdjustPolicy(QComboBox.AdjustToMinimumContentsLengthWithIcon)
        self.combo_model.setMinimumContentsLength(14)
        self.combo_model.setMinimumWidth(140)
        self.combo_model.setMaximumWidth(280)
        top_lay.addWidget(self.combo_model)

        tab_strip = QFrame()
        tab_strip.setObjectName("NavTabStrip")
        strip_lay = QHBoxLayout(tab_strip)
        strip_lay.setContentsMargins(3, 3, 3, 3)
        strip_lay.setSpacing(3)

        self.nav_group = QButtonGroup(self)
        self.nav_group.setExclusive(True)

        self.tab_btn_chat = QPushButton("Czat")
        self.tab_btn_settings = QPushButton("Ustawienia")
        self.tab_btn_logs = QPushButton("Logi")

        for idx, btn in enumerate((self.tab_btn_chat, self.tab_btn_settings, self.tab_btn_logs)):
            btn.setObjectName("NavTabBtn")
            btn.setCheckable(True)
            btn.setCursor(Qt.PointingHandCursor)
            self.nav_group.addButton(btn, idx)
            strip_lay.addWidget(btn)
        self.tab_btn_chat.setChecked(True)
        top_lay.addWidget(tab_strip)

        right_lay.addWidget(topbar)

        self.stack = QStackedWidget()
        self.stack.addWidget(self._build_chat_page())
        self.settings_page = SettingsPage(
            cfg=self.cfg,
            appearance=self.appearance,
            files_cfg=self.files_cfg,
            py_cfg=self.py_cfg,
            web_cfg=self.web_cfg,
            settings_path=self.settings_mgr.path,
            get_window_metrics=self._current_window_metrics,
        )
        self.stack.addWidget(self.settings_page)
        self.stack.addWidget(self._build_logs_page())
        right_lay.addWidget(self.stack, 1)

        self.h_splitter.addWidget(right_panel)
        self.h_splitter.setStretchFactor(0, 0)
        self.h_splitter.setStretchFactor(1, 1)
        sw = max(190, min(460, self.appearance.sidebar_width))
        self.h_splitter.setSizes([sw, max(480, self.appearance.window_width - sw)])

        root_layout.addWidget(self.h_splitter, 1)

    def _build_chat_page(self) -> QFrame:
        chat_area = QFrame()
        chat_area.setObjectName("ChatArea")
        chat_lay = QVBoxLayout(chat_area)
        chat_lay.setContentsMargins(0, 0, 0, 12)
        chat_lay.setSpacing(8)

        self.viewport = ChatViewport(
            self.appearance,
            assistant_name=self._assistant_display_name(),
        )
        chat_lay.addWidget(self.viewport, 1)

        self.tool_panel = QFrame()
        self.tool_panel.setObjectName("ToolPanel")
        tp_lay = QVBoxLayout(self.tool_panel)
        tp_lay.setContentsMargins(12, 8, 12, 8)
        tp_lay.setSpacing(6)

        self._pending_row = QWidget()
        p_lay = QHBoxLayout(self._pending_row)
        p_lay.setContentsMargins(0, 0, 0, 0)
        p_lay.setSpacing(6)
        self.lbl_pending = QLabel("")
        self.lbl_pending.setObjectName("SectionHint")
        self.lbl_pending.setWordWrap(True)
        self.btn_preview_tools = QPushButton("Podgląd")
        self.btn_preview_tools.setObjectName("GhostBtn")
        self.btn_run_tools = QPushButton("Wykonaj")
        self.btn_run_tools.setObjectName("PrimaryBtn")
        self.btn_cancel_tools = QPushButton("Odrzuć")
        self.btn_cancel_tools.setObjectName("DangerBtn")
        for b in (self.btn_preview_tools, self.btn_run_tools, self.btn_cancel_tools):
            b.setCursor(Qt.PointingHandCursor)
        p_lay.addWidget(self.lbl_pending, 1)
        p_lay.addWidget(self.btn_preview_tools)
        p_lay.addWidget(self.btn_run_tools)
        p_lay.addWidget(self.btn_cancel_tools)
        tp_lay.addWidget(self._pending_row)

        self._web_pending_row = QWidget()
        wp_lay = QHBoxLayout(self._web_pending_row)
        wp_lay.setContentsMargins(0, 0, 0, 0)
        wp_lay.setSpacing(6)
        self.lbl_web_pending = QLabel("")
        self.lbl_web_pending.setObjectName("SectionHint")
        self.lbl_web_pending.setWordWrap(True)
        self.btn_preview_web = QPushButton("Podgląd")
        self.btn_preview_web.setObjectName("GhostBtn")
        self.btn_run_web = QPushButton("Szukaj")
        self.btn_run_web.setObjectName("PrimaryBtn")
        self.btn_cancel_web = QPushButton("Odrzuć")
        self.btn_cancel_web.setObjectName("DangerBtn")
        for b in (self.btn_preview_web, self.btn_run_web, self.btn_cancel_web):
            b.setCursor(Qt.PointingHandCursor)
        wp_lay.addWidget(self.lbl_web_pending, 1)
        wp_lay.addWidget(self.btn_preview_web)
        wp_lay.addWidget(self.btn_run_web)
        wp_lay.addWidget(self.btn_cancel_web)
        tp_lay.addWidget(self._web_pending_row)

        self._fallback_row = QWidget()
        fb_lay = QHBoxLayout(self._fallback_row)
        fb_lay.setContentsMargins(0, 0, 0, 0)
        fb_lay.setSpacing(6)
        lbl_fb = QLabel("W odpowiedzi wykryto zwykły blok ```python.")
        lbl_fb.setObjectName("SectionHint")
        self.btn_run_fallback = QPushButton("▶ Uruchom w Pythonie")
        self.btn_run_fallback.setObjectName("GhostBtn")
        self.btn_run_fallback.setCursor(Qt.PointingHandCursor)
        fb_lay.addWidget(lbl_fb, 1)
        fb_lay.addWidget(self.btn_run_fallback)
        tp_lay.addWidget(self._fallback_row)

        self._web_sources_row = QWidget()
        ws_lay = QHBoxLayout(self._web_sources_row)
        ws_lay.setContentsMargins(0, 0, 0, 0)
        ws_lay.setSpacing(6)
        lbl_sources = QLabel("Źródła:")
        lbl_sources.setObjectName("SectionHint")
        ws_lay.addWidget(lbl_sources)

        self._web_sources_scroll = QScrollArea()
        self._web_sources_scroll.setObjectName("ChipScroll")
        self._web_sources_scroll.setWidgetResizable(True)
        self._web_sources_scroll.setFrameShape(QFrame.NoFrame)
        self._web_sources_scroll.setVerticalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self._web_sources_scroll.setFixedHeight(36)
        self._web_sources_inner = QWidget()
        self._web_sources_inner.setObjectName("ChipContainer")
        self._web_sources_inner.setAttribute(Qt.WA_StyledBackground, True)
        self._web_sources_inner_lay = QHBoxLayout(self._web_sources_inner)
        self._web_sources_inner_lay.setContentsMargins(0, 0, 0, 0)
        self._web_sources_inner_lay.setSpacing(6)
        self._web_sources_scroll.setWidget(self._web_sources_inner)
        ws_lay.addWidget(self._web_sources_scroll, 1)

        self.btn_clear_web_sources = QPushButton("Ukryj")
        self.btn_clear_web_sources.setObjectName("GhostBtn")
        self.btn_clear_web_sources.setCursor(Qt.PointingHandCursor)
        ws_lay.addWidget(self.btn_clear_web_sources)
        tp_lay.addWidget(self._web_sources_row)

        self._files_row = QWidget()
        fr_lay = QHBoxLayout(self._files_row)
        fr_lay.setContentsMargins(0, 0, 0, 0)
        fr_lay.setSpacing(6)
        lbl_files = QLabel("Gotowe pliki:")
        lbl_files.setObjectName("SectionHint")
        fr_lay.addWidget(lbl_files)

        self._files_scroll = QScrollArea()
        self._files_scroll.setObjectName("ChipScroll")
        self._files_scroll.setWidgetResizable(True)
        self._files_scroll.setFrameShape(QFrame.NoFrame)
        self._files_scroll.setVerticalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self._files_scroll.setFixedHeight(36)
        self._files_inner = QWidget()
        self._files_inner.setObjectName("ChipContainer")
        self._files_inner.setAttribute(Qt.WA_StyledBackground, True)
        self._files_inner_lay = QHBoxLayout(self._files_inner)
        self._files_inner_lay.setContentsMargins(0, 0, 0, 0)
        self._files_inner_lay.setSpacing(6)
        self._files_scroll.setWidget(self._files_inner)
        fr_lay.addWidget(self._files_scroll, 1)

        self.btn_clear_file_chips = QPushButton("Ukryj")
        self.btn_clear_file_chips.setObjectName("GhostBtn")
        self.btn_clear_file_chips.setCursor(Qt.PointingHandCursor)
        fr_lay.addWidget(self.btn_clear_file_chips)
        tp_lay.addWidget(self._files_row)

        tool_wrap = QHBoxLayout()
        tool_wrap.setContentsMargins(20, 0, 20, 0)
        tool_wrap.addStretch(1)
        tool_wrap.addWidget(self.tool_panel, 10)
        tool_wrap.addStretch(1)
        chat_lay.addLayout(tool_wrap)

        composer_wrap = QHBoxLayout()
        composer_wrap.setContentsMargins(20, 0, 20, 0)
        composer_wrap.addStretch(1)
        self.composer = ComposerBox(
            image_exts=self.files_cfg.supported_image_exts,
            text_exts=self.files_cfg.supported_text_exts,
        )
        self._apply_composer_width()
        composer_wrap.addWidget(self.composer, 10)
        composer_wrap.addStretch(1)
        chat_lay.addLayout(composer_wrap)

        status_row = QHBoxLayout()
        status_row.setContentsMargins(24, 0, 24, 0)
        status_row.setSpacing(8)
        self.lbl_status = QLabel("Gotowy (pierwsza wiadomość załaduje model do VRAM)")
        self.lbl_status.setObjectName("StatusLabel")
        self.lbl_status.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        self.lbl_status.setMinimumWidth(0)
        self.lbl_status.setToolTip(self.lbl_status.text())
        status_row.addWidget(self.lbl_status, 1)

        self.btn_toggle_web = QPushButton("🌐 Auto-szukaj: WYŁ.")
        self.btn_toggle_web.setObjectName("GhostBtn")
        self.btn_toggle_web.setCheckable(True)
        self.btn_toggle_web.setCursor(Qt.PointingHandCursor)
        self.btn_toggle_web.setToolTip(
            "Gdy włączone (tryb Pre-search), każde pytanie najpierw szuka aktualnych informacji w sieci "
            "zanim trafi do modelu."
        )
        status_row.addWidget(self.btn_toggle_web)

        self.btn_open_outputs = QPushButton("📂 Pliki (0)")
        self.btn_open_outputs.setObjectName("GhostBtn")
        self.btn_open_outputs.setCursor(Qt.PointingHandCursor)
        self.btn_open_outputs.setToolTip("Otwórz folder wyjściowy z wygenerowanymi plikami")
        status_row.addWidget(self.btn_open_outputs)

        chat_lay.addLayout(status_row)
        return chat_area

    def _build_logs_page(self) -> QFrame:
        log_page = QFrame()
        log_page.setObjectName("LogPage")
        lay = QVBoxLayout(log_page)
        lay.setContentsMargins(20, 14, 20, 16)
        lay.setSpacing(10)

        hdr = QHBoxLayout()
        lbl = QLabel("Logi procesu (stderr / chat-mode / Python / Internet)")
        lbl.setObjectName("HeaderTitle")
        hdr.addWidget(lbl)
        hdr.addStretch()
        self.btn_clear_logs = QPushButton("Wyczyść logi")
        self.btn_clear_logs.setObjectName("GhostBtn")
        self.btn_clear_logs.setCursor(Qt.PointingHandCursor)
        hdr.addWidget(self.btn_clear_logs)
        lay.addLayout(hdr)

        self.txt_logs = QPlainTextEdit()
        self.txt_logs.setObjectName("LogBox")
        self.txt_logs.setReadOnly(True)
        lay.addWidget(self.txt_logs, 1)
        return log_page

    def _connect_signals(self) -> None:
        self.btn_toggle_sidebar.clicked.connect(self._toggle_sidebar)
        self.btn_new_chat.clicked.connect(self._create_new_chat)
        self.title_bar.minimize_clicked.connect(self.showMinimized)
        self.title_bar.maximize_toggled.connect(self._toggle_maximize)
        self.title_bar.close_clicked.connect(self.close)
        self.conv_list.currentItemChanged.connect(self._on_conv_selected)
        self.conv_list.rename_requested.connect(self._rename_conversation)
        self.conv_list.delete_requested.connect(self._delete_conversation)
        self.combo_model.currentIndexChanged.connect(self._on_model_selected)
        self.nav_group.buttonClicked[int].connect(self._switch_tab)

        self.settings_page.settings_applied.connect(self._on_settings_applied)
        self.btn_clear_logs.clicked.connect(self.txt_logs.clear)

        self.btn_preview_tools.clicked.connect(self._preview_pending_actions)
        self.btn_run_tools.clicked.connect(self._execute_pending_actions)
        self.btn_cancel_tools.clicked.connect(self._cancel_or_dismiss_tools)
        self.btn_run_fallback.clicked.connect(self._execute_fallback_actions)
        self.btn_clear_file_chips.clicked.connect(self._clear_file_chips)

        self.btn_preview_web.clicked.connect(self._preview_web_actions)
        self.btn_run_web.clicked.connect(self._execute_web_pending_actions)
        self.btn_cancel_web.clicked.connect(self._cancel_or_dismiss_web)
        self.btn_clear_web_sources.clicked.connect(self._clear_web_sources)
        self.btn_toggle_web.clicked.connect(self._on_toggle_presearch)

        self.btn_open_outputs.clicked.connect(self._open_outputs_folder)

        self.composer.send_requested.connect(self._on_send)
        self.composer.cancel_requested.connect(self._on_cancel_requested)

        self.runner.assistant_text_updated.connect(self.viewport.set_assistant_text)
        self.runner.stderr_chunk.connect(self._on_stderr)
        self.runner.status_changed.connect(self._set_status)
        self.runner.turn_finished.connect(self._on_turn_finished)
        self.runner.validation_failed.connect(lambda m: QMessageBox.warning(self, "Błąd konfiguracji", m))

    def _setup_shortcuts(self) -> None:
        QShortcut(QKeySequence("Ctrl+N"), self, activated=self._create_new_chat)
        QShortcut(QKeySequence("Ctrl+B"), self, activated=self._toggle_sidebar)
        QShortcut(QKeySequence("Ctrl+,"), self, activated=lambda: self._switch_tab(self._TAB_SETTINGS))
        QShortcut(QKeySequence("Ctrl+L"), self, activated=lambda: self._switch_tab(self._TAB_LOGS))

    def _refresh_model_selector(self) -> None:
        self._model_paths = _discover_models(self.cfg.model_path)
        self.combo_model.blockSignals(True)
        self.combo_model.clear()
        active_idx = 0
        for idx, p in enumerate(self._model_paths):
            label = p.name if p.name else "(brak modelu)"
            self.combo_model.addItem(label, str(p))
            self.combo_model.setItemData(idx, str(p), Qt.ToolTipRole)
            if _same_path(p, self.cfg.model_path):
                active_idx = idx
        if self._model_paths:
            self.combo_model.setCurrentIndex(active_idx)
            self.combo_model.setToolTip(str(self._model_paths[active_idx]))
        self.combo_model.blockSignals(False)

    def _restore_active_model_in_combo(self) -> None:
        self.combo_model.blockSignals(True)
        for idx, p in enumerate(self._model_paths):
            if _same_path(p, self.cfg.model_path):
                self.combo_model.setCurrentIndex(idx)
                break
        self.combo_model.blockSignals(False)

    def _apply_model_branding(self) -> None:
        display_name = self._assistant_display_name()
        self.title_bar.set_title(_APP_WINDOW_TITLE)
        self.lbl_brand.setText("LLM · LOCAL")
        self.lbl_brand.setToolTip(str(self.cfg.model_path))
        self.viewport.set_assistant_name(display_name, update_existing=True)
        self.composer.set_assistant_name(display_name)

    def _on_model_selected(self, index: int) -> None:
        if index < 0 or index >= len(self._model_paths):
            return
        chosen = self._model_paths[index]
        if _same_path(chosen, self.cfg.model_path):
            return
        if self._is_busy():
            self._restore_active_model_in_combo()
            QMessageBox.information(
                self,
                "Praca w toku",
                "Poczekaj na zakończenie bieżącej operacji przed zmianą modelu.",
            )
            return

        self.cfg.model_path = chosen
        matched_mmproj = _find_matching_mmproj(chosen, self.cfg.mmproj_path)
        if matched_mmproj is not None:
            self.cfg.mmproj_path = matched_mmproj
            mmproj_note = f" · mmproj: {matched_mmproj.name}"
        elif str(self.cfg.mmproj_path).strip() and self.cfg.mmproj_path.is_file():
            mmproj_note = " — sprawdź mmproj w Ustawienia → Ścieżki i CLI"
        else:
            mmproj_note = ""

        self.combo_model.setToolTip(str(chosen))
        self.runner.mark_needs_clear()
        self.settings_mgr.save(self.cfg, self.appearance, self.files_cfg, self.py_cfg, self.web_cfg)
        self._apply_model_branding()
        self._set_status(f"Wybrano model: {chosen.name}{mmproj_note}")

    def _current_window_metrics(self) -> tuple[int, int, bool, int, bool]:
        win_max = self.isMaximized()
        if win_max:
            ng = self.normalGeometry()
            win_w = ng.width() if ng.width() >= 720 else self.appearance.window_width
            win_h = ng.height() if ng.height() >= 520 else self.appearance.window_height
        else:
            win_w = self.width()
            win_h = self.height()

        show_side = self.sidebar.isVisible()
        side_w = self.appearance.sidebar_width
        if show_side:
            sizes = self.h_splitter.sizes()
            if sizes and sizes[0] >= 190:
                side_w = sizes[0]
        return win_w, win_h, win_max, side_w, show_side

    def _sync_window_metrics_to_appearance(self) -> None:
        win_w, win_h, win_max, side_w, show_side = self._current_window_metrics()
        self.appearance.window_width = win_w
        self.appearance.window_height = win_h
        self.appearance.window_maximized = win_max
        self.appearance.sidebar_width = side_w
        self.appearance.show_sidebar = show_side

    def _switch_tab(self, index: int) -> None:
        if index == self._TAB_SETTINGS and self.stack.currentIndex() != self._TAB_SETTINGS:
            self._sync_window_metrics_to_appearance()
            self.settings_page.load_settings(
                self.cfg, self.appearance, self.files_cfg, self.py_cfg, self.web_cfg
            )
        self.stack.setCurrentIndex(index)
        btn = self.nav_group.button(index)
        if btn is not None and not btn.isChecked():
            btn.setChecked(True)

    def _apply_composer_width(self) -> None:
        if self.appearance.chat_max_width > 0:
            self.composer.setMaximumWidth(self.appearance.chat_max_width)
            self.tool_panel.setMaximumWidth(self.appearance.chat_max_width)
        else:
            self.composer.setMaximumWidth(16_777_215)
            self.tool_panel.setMaximumWidth(16_777_215)

    def _apply_sidebar_visibility(self, visible: bool) -> None:
        self.sidebar.setVisible(visible)
        self.appearance.show_sidebar = visible

    def _toggle_sidebar(self) -> None:
        if self.sidebar.isVisible():
            sizes = self.h_splitter.sizes()
            if sizes and sizes[0] >= 190:
                self.appearance.sidebar_width = sizes[0]
            self._apply_sidebar_visibility(False)
        else:
            self._apply_sidebar_visibility(True)
            sw = max(190, min(460, self.appearance.sidebar_width))
            total = max(self.width(), 720)
            self.h_splitter.setSizes([sw, max(320, total - sw)])

    def _update_responsive_topbar(self) -> None:
        self.combo_model.setVisible(self.width() >= 900)

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        self._update_responsive_topbar()

    def _update_web_toggle_btn(self) -> None:
        if not self.web_cfg.enabled:
            self.btn_toggle_web.setEnabled(False)
            self.btn_toggle_web.setChecked(False)
            self.btn_toggle_web.setText("🌐 Sieć: wył.")
        elif self.web_cfg.presearch_enabled:
            self.btn_toggle_web.setEnabled(True)
            self.btn_toggle_web.setChecked(True)
            self.btn_toggle_web.setText("🌐 Auto-szukaj: WŁ.")
        else:
            self.btn_toggle_web.setEnabled(True)
            self.btn_toggle_web.setChecked(False)
            self.btn_toggle_web.setText("🌐 Auto-szukaj: WYŁ.")

    def _on_toggle_presearch(self) -> None:
        if not self.web_cfg.enabled:
            return
        self.web_cfg.presearch_enabled = self.btn_toggle_web.isChecked()
        self._update_web_toggle_btn()
        self.settings_mgr.save(self.cfg, self.appearance, self.files_cfg, self.py_cfg, self.web_cfg)
        state = "włączony" if self.web_cfg.presearch_enabled else "wyłączony"
        self._set_status(f"Tryb Pre-search (szukanie przed pytaniem): {state}")

    def _on_settings_applied(
        self,
        new_cfg: InferenceConfig,
        new_app: AppearanceSettings,
        new_files: FilesAndLimitsConfig,
        new_py: PythonToolsConfig,
        new_web: WebSearchConfig,
        return_to_chat: bool,
    ) -> None:
        old_cfg = self.cfg
        old_app = self.appearance
        old_py = self.py_cfg
        old_web = self.web_cfg
        old_sessions = self.files_cfg.sessions_dir.resolve()
        new_sessions = new_files.sessions_dir.resolve()

        try:
            new_files.sessions_dir.mkdir(parents=True, exist_ok=True)
            new_files.temp_media_dir.mkdir(parents=True, exist_ok=True)
            if new_py.enabled:
                new_py.output_dir.mkdir(parents=True, exist_ok=True)
        except Exception as exc:
            QMessageBox.warning(self, "Nieprawidłowy folder", f"Nie można utworzyć folderu roboczego:\n{exc}")
            return

        sessions_changed = old_sessions != new_sessions
        if sessions_changed and self._is_busy():
            QMessageBox.warning(
                self,
                "Praca w toku",
                "Zatrzymaj bieżącą odpowiedź/skrypt/wyszukiwanie przed zmianą folderu sesji.",
            )
            return

        self.cfg = new_cfg
        self.appearance = new_app
        self.files_cfg = new_files
        self.py_cfg = new_py
        self.web_cfg = new_web
        self.settings_mgr.save(self.cfg, self.appearance, self.files_cfg, self.py_cfg, self.web_cfg)
        self._sync_app_font()
        app_instance = QApplication.instance()
        if app_instance is not None:
            app_instance.setStyleSheet(build_qss(self.appearance))

        self._refresh_model_selector()
        self._apply_model_branding()
        self.composer.set_supported_exts(
            self.files_cfg.supported_image_exts,
            self.files_cfg.supported_text_exts,
        )
        self._apply_composer_width()
        self.viewport.apply_appearance(self.appearance)
        self.title_bar.apply_theme(self.appearance)
        self._apply_dwm_window_style()
        self.conv_list.apply_theme(self.appearance)
        self.settings_page.update_preview(self.appearance)

        if (
            not _same_path(old_cfg.model_path, new_cfg.model_path)
            or not _same_path(old_cfg.mmproj_path, new_cfg.mmproj_path)
            or old_py.enabled != new_py.enabled
            or old_py.extra_instruction != new_py.extra_instruction
            or not _same_path(old_py.output_dir, new_py.output_dir)
            or old_web.enabled != new_web.enabled
            or old_web.extra_instruction != new_web.extra_instruction
        ):
            self.runner.mark_needs_clear()

        if (
            old_app.show_sidebar != new_app.show_sidebar
            or old_app.sidebar_width != new_app.sidebar_width
        ):
            self._apply_sidebar_visibility(new_app.show_sidebar)
            if new_app.show_sidebar:
                sw = max(190, min(460, new_app.sidebar_width))
                self.h_splitter.setSizes([sw, max(320, self.width() - sw)])

        if old_app.window_maximized != new_app.window_maximized:
            if new_app.window_maximized:
                self.showMaximized()
            else:
                self.showNormal()
                self.resize(max(720, new_app.window_width), max(520, new_app.window_height))
        elif (
            not new_app.window_maximized
            and (old_app.window_width != new_app.window_width or old_app.window_height != new_app.window_height)
        ):
            self.resize(max(720, new_app.window_width), max(520, new_app.window_height))

        if sessions_changed:
            self.store = SessionStore(self.files_cfg.sessions_dir)
            convs = self.store.list_conversations()
            self.current_conv = convs[0] if convs else None
            self.runner.mark_needs_clear()
            self._refresh_sidebar()
            self._load_conversation(self.current_conv)

        self._refresh_output_dir_count()
        self._update_web_toggle_btn()
        self._refresh_tool_panel()
        self._set_status("Zapisano wszystkie ustawienia do settings.json")

        if return_to_chat:
            self._switch_tab(self._TAB_CHAT)

    def _refresh_sidebar(self) -> None:
        self._conversations = self.store.list_conversations()
        self.conv_list.blockSignals(True)
        self.conv_list.clear()
        selected_row = -1
        active_id = self.current_conv.id if self.current_conv is not None else None
        for idx, c in enumerate(self._conversations):
            item = QListWidgetItem(c.title)
            item.setData(Qt.UserRole, c.id)
            item.setToolTip(c.title)
            self.conv_list.addItem(item)
            if active_id is not None and c.id == active_id:
                selected_row = idx
        if selected_row >= 0:
            self.conv_list.setCurrentRow(selected_row)
        else:
            self.conv_list.clearSelection()
            self.conv_list.setCurrentItem(None)
        self.conv_list.blockSignals(False)

    def _load_conversation(self, conv: Conversation | None) -> None:
        self.current_conv = conv
        self.lbl_title.setText(conv.title if conv is not None else "Nowy czat")
        self._pending_actions.clear()
        self._fallback_actions.clear()
        self._web_pending_actions.clear()
        self._web_sources.clear()
        self._web_presearch_context = None
        self._refresh_tool_panel()
        self.viewport.clear_messages()
        if conv is None or not conv.messages:
            self.viewport.show_empty_state()
            return
        for m in conv.messages:
            self.viewport.add_message(m)

    def _on_conv_selected(self, current: QListWidgetItem | None, _prev) -> None:
        if current is None:
            return
        if self._is_busy():
            self._select_current_in_sidebar()
            return
        cid = current.data(Qt.UserRole)
        for c in self._conversations:
            if c.id == cid:
                self._load_conversation(c)
                if self.stack.currentIndex() != self._TAB_CHAT:
                    self._switch_tab(self._TAB_CHAT)
                break

    def _select_current_in_sidebar(self) -> None:
        self.conv_list.blockSignals(True)
        if self.current_conv is None:
            self.conv_list.clearSelection()
            self.conv_list.setCurrentItem(None)
        else:
            matched = False
            for idx in range(self.conv_list.count()):
                if self.conv_list.item(idx).data(Qt.UserRole) == self.current_conv.id:
                    self.conv_list.setCurrentRow(idx)
                    matched = True
                    break
            if not matched:
                self.conv_list.clearSelection()
                self.conv_list.setCurrentItem(None)
        self.conv_list.blockSignals(False)

    def _create_new_chat(self) -> None:
        if self._is_busy():
            QMessageBox.information(
                self, "Praca w toku", "Poczekaj na zakończenie operacji przed zmianą czatu."
            )
            return
        self.current_conv = None
        self.runner.mark_needs_clear()
        self._refresh_sidebar()
        self._load_conversation(None)
        self._switch_tab(self._TAB_CHAT)
        self.composer.input_edit.setFocus()

    def _rename_conversation(self, conv_id: str) -> None:
        if self._is_busy():
            return

        conv = next((c for c in self._conversations if c.id == conv_id), None)
        if conv is None:
            return

        dlg = TextInputDialog(
            title="Zmień nazwę czatu",
            initial_text=conv.title,
            placeholder="Wpisz nazwę rozmowy…",
            confirm_text="Zapisz",
            cancel_text="Anuluj",
            appearance=self.appearance,
            parent=self,
        )
        if dlg.exec_() != QDialog.Accepted:
            return

        cleaned = dlg.value()
        if not cleaned or cleaned == conv.title:
            return

        conv.title = cleaned
        self.store.save(conv)
        if self.current_conv is not None and conv.id == self.current_conv.id:
            self.current_conv.title = cleaned
            self.lbl_title.setText(cleaned)
        self._refresh_sidebar()

    def _delete_conversation(self, conv_id: str | None = None) -> None:
        if self._is_busy():
            return

        target_id = conv_id or (self.current_conv.id if self.current_conv is not None else None)
        if not target_id:
            return

        conv = next((c for c in self._conversations if c.id == target_id), None)
        if conv is None:
            return

        dlg = ConfirmDialog(
            title=f"Usunąć rozmowę „{conv.title}”?",
            message="Tej operacji nie można cofnąć.",
            confirm_text="Usuń",
            cancel_text="Anuluj",
            danger=True,
            appearance=self.appearance,
            parent=self,
        )
        if dlg.exec_() != QDialog.Accepted:
            return

        deleting_current = self.current_conv is not None and target_id == self.current_conv.id
        self.store.delete(target_id)
        convs = self.store.list_conversations()

        if deleting_current:
            self.current_conv = convs[0] if convs else None
            self.runner.mark_needs_clear()
            self._refresh_sidebar()
            self._load_conversation(self.current_conv)
        else:
            self._refresh_sidebar()

    def _recent_tool_input_files(
        self,
        current_images: list[Path],
        current_files: list[Path],
    ) -> list[Path]:
        candidates: list[Path] = [*current_files, *current_images]
        history_msgs = self.current_conv.messages[-4:] if self.current_conv is not None else []
        for msg in reversed(history_msgs):
            candidates.extend(Path(p) for p in msg.files)
            candidates.extend(Path(p) for p in msg.images)
        seen: set[Path] = set()
        out: list[Path] = []
        for p in candidates:
            try:
                rp = p.resolve()
            except OSError:
                continue
            if rp.is_file() and rp not in seen:
                seen.add(rp)
                out.append(rp)
                if len(out) >= 6:
                    break
        return out

    def _on_cancel_requested(self) -> None:
        if self._web_worker is not None and self._web_presearch_context is not None:
            self._web_presearch_context = None
            self._retire_web_worker()
            self.composer.set_running(False)
            self._set_status("Anulowano wyszukiwanie w internecie")
            self._refresh_tool_panel()
            return
        if self.runner.is_running:
            self.runner.cancel()
            return
        if self._web_worker is not None:
            self._retire_web_worker()
            self.composer.set_running(False)
            self._set_status("Anulowano wyszukiwanie w internecie")
            self._refresh_tool_panel()
            return
        if self._tool_worker is not None:
            self._tool_worker.stop()
            self._set_status("Zatrzymywanie skryptu Python…")

    def _on_send(self, prompt: str, images: list[Path], files: list[Path]) -> None:
        if self.runner.is_running:
            return
        if self._tool_worker is not None:
            QMessageBox.information(
                self, "Python pracuje", "Poczekaj na zakończenie wykonywania skryptu lub zatrzymaj go."
            )
            return
        if self._web_worker is not None:
            QMessageBox.information(
                self, "Wyszukiwanie trwa", "Poczekaj na zakończenie wyszukiwania lub kliknij Stop."
            )
            return

        self._auto_steps_used = 0
        self._web_auto_steps_used = 0
        self._pending_actions.clear()
        self._fallback_actions.clear()
        self._web_pending_actions.clear()
        self._web_sources.clear()
        self._refresh_tool_panel()

        if self.web_cfg.enabled and self.web_cfg.presearch_enabled and prompt.strip():
            errors = self.runner.validate(self.cfg, images)
            if errors:
                QMessageBox.warning(self, "Błąd konfiguracji", "\n\n".join(errors))
                return
            self._web_presearch_context = (prompt, images, files)
            self.composer.set_running(True)
            self._set_status("Wyszukiwanie aktualnych informacji w sieci…")
            self._start_web_worker([WebAction(kind="search", target=prompt.strip())], mode="presearch")
            return

        self._send_turn(prompt, images, files)

    def _send_turn(
        self,
        prompt: str,
        images: list[Path],
        files: list[Path],
        model_prompt: str | None = None,
    ) -> None:
        errors = self.runner.validate(self.cfg, images)
        if errors:
            QMessageBox.warning(self, "Błąd konfiguracji", "\n\n".join(errors))
            self.composer.set_running(False)
            return

        created_now = False
        if self.current_conv is None:
            clean = " ".join(prompt.split())
            title = (clean[:36] + "…") if len(clean) > 36 else (clean or "Nowy czat")
            self.current_conv = self.store.create_conversation(title)
            created_now = True

        history_snapshot = list(self.current_conv.messages)
        tool_inputs = self._recent_tool_input_files(images, files) if self.py_cfg.enabled else []

        user_msg = ChatMessage(
            role="user",
            text=prompt,
            images=[str(p) for p in images],
            files=[str(p) for p in files],
        )

        self.current_conv.messages.append(user_msg)
        if self.current_conv.title == "Nowy czat":
            clean = " ".join(prompt.split())
            self.current_conv.title = (clean[:36] + "…") if len(clean) > 36 else clean
        self.lbl_title.setText(self.current_conv.title)

        self.store.save(self.current_conv)
        self._refresh_sidebar()

        self.viewport.add_message(user_msg)
        self.viewport.begin_assistant_stream()
        self.composer.set_running(True)

        ok = self.runner.start_turn(
            cfg=self.cfg,
            conv_id=self.current_conv.id,
            history=history_snapshot,
            user_prompt=model_prompt if model_prompt is not None else prompt,
            image_paths=images,
            extra_files=files,
            files_cfg=self.files_cfg,
            py_cfg=self.py_cfg,
            tool_input_files=tool_inputs,
            web_cfg=self.web_cfg,
        )
        if not ok:
            if created_now:
                self.store.delete(self.current_conv.id)
                self.current_conv = None
                self.lbl_title.setText("Nowy czat")
                self._refresh_sidebar()
            else:
                self.current_conv.messages.pop()
                self.store.save(self.current_conv)
            self.viewport.finish_assistant_stream("(nie udało się uruchomić procesu)")
            self.composer.set_running(False)

    def _on_stderr(self, chunk: str) -> None:
        self.txt_logs.moveCursor(QTextCursor.End)
        self.txt_logs.insertPlainText(chunk)
        self.txt_logs.ensureCursorVisible()

    def _on_turn_finished(self, text: str, ok: bool, status_label: str) -> None:
        self.composer.set_running(False)
        self._set_status(status_label)
        final_text = text.strip() or "(brak odpowiedzi)"
        self.viewport.set_assistant_text(final_text)
        self.viewport.finish_assistant_stream(fallback_if_empty=final_text)

        if self.current_conv is not None:
            self.current_conv.messages.append(ChatMessage(role="assistant", text=final_text))
            self.store.save(self.current_conv)


        if not ok:
            self._switch_tab(self._TAB_LOGS)
            return

        py_actions = parse_tool_actions(final_text) if self.py_cfg.enabled else []
        web_actions = parse_web_actions(final_text) if self.web_cfg.enabled else []

        if not py_actions and not web_actions:
            self._fallback_actions = (
                extract_fallback_python_blocks(final_text) if self.py_cfg.enabled else []
            )
            self._refresh_tool_panel()
            return

        self._fallback_actions.clear()

        py_auto: list[ToolAction] = []
        py_manual: list[ToolAction] = []
        saved_now: list[Path] = []
        save_errors: list[str] = []

        for act in py_actions:
            if act.kind == "file" and self.py_cfg.auto_save_files and not is_executable_ext(act.filename):
                s_ok, target, err = save_direct_file(
                    act, self.py_cfg.output_dir, self._py_max_write_bytes()
                )
                if s_ok and target is not None:
                    saved_now.append(target)
                    self._on_stderr(f"[python-tools] Auto-zapisano plik: {target}\n")
                else:
                    save_errors.append(err)
                    self._on_stderr(f"[python-tools] BŁĄD auto-zapisu: {err}\n")
            elif (
                act.kind == "python"
                and self.py_cfg.auto_run
                and self._auto_steps_used < self.py_cfg.max_auto_steps
            ):
                py_auto.append(act)
            else:
                py_manual.append(act)

        if saved_now:
            self._merge_generated_files(saved_now)
            self._set_status(f"Zapisano plików: {len(saved_now)}")
        if save_errors:
            self._set_status(f"Błąd zapisu pliku: {save_errors[0]}")

        web_auto: list[WebAction] = []
        web_manual: list[WebAction] = []
        if web_actions:
            if self.web_cfg.auto_run and self._web_auto_steps_used < self.web_cfg.max_auto_steps:
                web_auto = list(web_actions)
            else:
                web_manual = list(web_actions)

        if py_actions:
            self._pending_actions = py_manual
        if web_actions:
            self._web_pending_actions = web_manual

        if web_auto:
            if py_auto:
                self._pending_actions.extend(py_auto)
            self._start_web_worker(web_auto, mode="tool")
        elif py_auto:
            self._start_tool_worker(py_auto)
        else:
            self._refresh_tool_panel()

    def _py_max_write_bytes(self) -> int:
        return self.py_cfg.max_file_write_bytes

    def _preview_pending_actions(self) -> None:
        if not self._pending_actions:
            return
        dlg = QDialog(self)
        dlg.setWindowTitle("Podgląd kodu / plików do wykonania")
        dlg.resize(740, 520)
        lay = QVBoxLayout(dlg)

        edit = QPlainTextEdit()
        edit.setReadOnly(True)
        edit.setFont(QFont(self.appearance.code_font_family, max(9, self.appearance.code_font_size)))
        chunks: list[str] = []
        for idx, act in enumerate(self._pending_actions, start=1):
            hdr = (
                f"=== #{idx}: PYTHON (python-run) ==="
                if act.kind == "python"
                else f"=== #{idx}: PLIK ({act.filename}) ==="
            )
            chunks.append(f"{hdr}\n{act.content}")
        edit.setPlainText("\n\n".join(chunks))
        lay.addWidget(edit, 1)

        btns = QDialogButtonBox(QDialogButtonBox.Close)
        run_btn = btns.addButton("Wykonaj teraz", QDialogButtonBox.AcceptRole)
        run_btn.clicked.connect(dlg.accept)
        btns.rejected.connect(dlg.reject)
        lay.addWidget(btns)

        if dlg.exec_() == QDialog.Accepted:
            self._execute_pending_actions()

    def _execute_pending_actions(self) -> None:
        if not self._pending_actions or self._tool_worker is not None or self._web_worker is not None:
            return
        acts = list(self._pending_actions)
        self._pending_actions.clear()
        self._start_tool_worker(acts)

    def _execute_fallback_actions(self) -> None:
        if not self._fallback_actions or self._tool_worker is not None or self._web_worker is not None:
            return
        acts = [self._fallback_actions[-1]]
        self._fallback_actions.clear()
        self._start_tool_worker(acts)

    def _cancel_or_dismiss_tools(self) -> None:
        if self._tool_worker is not None:
            self._tool_worker.stop()
            self._set_status("Zatrzymywanie skryptu Python…")
            return
        self._pending_actions.clear()
        self._refresh_tool_panel()

    def _start_tool_worker(self, actions: list[ToolAction]) -> None:
        self._tool_conv_id = self.current_conv.id if self.current_conv is not None else None
        tool_inputs = self._recent_tool_input_files([], [])
        self._tool_worker = ToolExecutionWorker(
            actions=actions,
            py_cfg=self.py_cfg,
            temp_dir=self.files_cfg.temp_media_dir,
            input_files=tool_inputs,
            parent=self,
        )
        self._tool_worker.log_line.connect(self._on_stderr)
        self._tool_worker.finished_report.connect(self._on_tool_finished)
        self.composer.set_running(True)
        self._set_status("Uruchamianie Pythona lokalnie…")
        self._refresh_tool_panel()
        self._tool_worker.start()

    def _on_tool_finished(self, report: ExecutionReport) -> None:
        sender = self.sender()
        if sender is not None and sender is not self._tool_worker:
            return
        worker = self._tool_worker
        worker_conv_id = self._tool_conv_id
        self._tool_worker = None
        self._tool_conv_id = None
        if worker is not None:
            worker.deleteLater()

        if report.saved_files:
            self._merge_generated_files(report.saved_files)
        self._refresh_output_dir_count()
        self._set_status(report.summary)
        self._refresh_tool_panel()

        if self._shutting_down:
            return

        if (
            self.py_cfg.enabled
            and self.py_cfg.auto_feedback
            and self.current_conv is not None
            and worker_conv_id == self.current_conv.id
            and not self.runner.is_running
            and self._web_worker is None
            and self._auto_steps_used < self.py_cfg.max_auto_steps
            and (not report.ok or report.saved_files or report.stdout.strip())
        ):
            self._auto_steps_used += 1
            fb = format_feedback_prompt(report, self.py_cfg.max_stdout_chars)
            self._send_turn(fb, [], [])
        else:
            self.composer.set_running(False)

    def _preview_web_actions(self) -> None:
        if not self._web_pending_actions:
            return
        dlg = QDialog(self)
        dlg.setWindowTitle("Podgląd zapytań internetowych")
        dlg.resize(620, 320)
        lay = QVBoxLayout(dlg)

        edit = QPlainTextEdit()
        edit.setReadOnly(True)
        lines = [
            f"#{idx}  {a.kind.upper()}: {a.target}"
            for idx, a in enumerate(self._web_pending_actions, start=1)
        ]
        edit.setPlainText("\n".join(lines))
        lay.addWidget(edit, 1)

        btns = QDialogButtonBox(QDialogButtonBox.Close)
        run_btn = btns.addButton("Szukaj teraz", QDialogButtonBox.AcceptRole)
        run_btn.clicked.connect(dlg.accept)
        btns.rejected.connect(dlg.reject)
        lay.addWidget(btns)

        if dlg.exec_() == QDialog.Accepted:
            self._execute_web_pending_actions()

    def _execute_web_pending_actions(self) -> None:
        if not self._web_pending_actions or self._web_worker is not None or self._tool_worker is not None:
            return
        acts = list(self._web_pending_actions)
        self._web_pending_actions.clear()
        self._start_web_worker(acts, mode="tool")

    def _cancel_or_dismiss_web(self) -> None:
        if self._web_worker is not None:
            self._web_presearch_context = None
            self._retire_web_worker()
            self.composer.set_running(False)
            self._set_status("Anulowano wyszukiwanie w internecie")
            self._refresh_tool_panel()
            return
        self._web_pending_actions.clear()
        self._refresh_tool_panel()

    def _retire_web_worker(self) -> None:
        worker = self._web_worker
        if worker is None:
            return
        self._web_worker = None
        self._web_conv_id = None
        worker.stop()
        try:
            worker.log_line.disconnect()
        except Exception:
            pass
        try:
            worker.finished_report.disconnect()
        except Exception:
            pass
        self._retired_web_workers.append(worker)
        worker.finished.connect(lambda w=worker: self._cleanup_retired_worker(w))

    def _cleanup_retired_worker(self, worker: QThread) -> None:
        if worker in self._retired_web_workers:
            self._retired_web_workers.remove(worker)
        worker.deleteLater()

    def _start_web_worker(self, actions: list[WebAction], mode: str) -> None:
        self._web_conv_id = self.current_conv.id if self.current_conv is not None else None
        worker = WebSearchWorker(actions=actions, web_cfg=self.web_cfg, mode=mode, parent=self)
        self._web_worker = worker
        worker.log_line.connect(self._on_stderr)
        worker.finished_report.connect(self._on_web_finished)
        self.composer.set_running(True)
        self._set_status("Szukanie w internecie…")
        self._refresh_tool_panel()
        worker.start()

    def _on_web_finished(self, report: WebReport) -> None:
        sender = self.sender()
        if sender is not None and sender is not self._web_worker:
            return
        worker = self._web_worker
        worker_conv_id = self._web_conv_id
        presearch_ctx = self._web_presearch_context

        self._web_worker = None
        self._web_conv_id = None
        self._web_presearch_context = None
        if worker is not None:
            worker.deleteLater()

        if self._shutting_down:
            return

        if report.results:
            self._web_sources = [(r.title or r.url, r.url) for r in report.results if r.url][:8]
        self._set_status(report.summary)
        self._refresh_tool_panel()

        if report.mode == "presearch" and presearch_ctx is not None:
            orig_prompt, images, files = presearch_ctx
            if report.results:
                model_prompt = f"{report.formatted_for_model}\n\nPytanie użytkownika:\n{orig_prompt}"
            else:
                model_prompt = (
                    f"[Wyszukiwanie w sieci nie zwróciło wyników: {report.summary}]\n\n"
                    f"Pytanie użytkownika:\n{orig_prompt}"
                )
            self._send_turn(orig_prompt, images, files, model_prompt=model_prompt)
            return

        if (
            self.web_cfg.enabled
            and self.web_cfg.auto_feedback
            and self.current_conv is not None
            and worker_conv_id == self.current_conv.id
            and not self.runner.is_running
            and self._tool_worker is None
            and self._web_auto_steps_used < self.web_cfg.max_auto_steps
        ):
            self._web_auto_steps_used += 1
            self._send_turn(
                f"[Internet: {report.summary}]",
                [],
                [],
                model_prompt=report.formatted_for_model,
            )
        else:
            self.composer.set_running(False)

    def _clear_web_sources(self) -> None:
        self._web_sources.clear()
        self._refresh_tool_panel()

    def _merge_generated_files(self, new_files: list[Path]) -> None:
        seen: set[Path] = set()
        merged: list[Path] = []
        for p in [*new_files, *self._generated_files]:
            try:
                rp = p.resolve()
            except OSError:
                continue
            if rp.is_file() and rp not in seen:
                seen.add(rp)
                merged.append(rp)
        self._generated_files = merged[: max(1, self.py_cfg.max_output_files)]
        self._refresh_output_dir_count()
        self._refresh_tool_panel()

    def _clear_file_chips(self) -> None:
        self._generated_files.clear()
        self._refresh_tool_panel()

    def _refresh_output_dir_count(self) -> None:
        out_dir = self.py_cfg.output_dir
        count = 0
        if out_dir.is_dir():
            try:
                count = sum(1 for p in out_dir.iterdir() if p.is_file())
            except OSError:
                count = 0
        self.btn_open_outputs.setText(f"📂 Pliki ({count})")

    def _refresh_tool_panel(self) -> None:
        py_running = self._tool_worker is not None
        has_py_pending = bool(self._pending_actions)
        web_running = self._web_worker is not None
        has_web_pending = bool(self._web_pending_actions)
        has_fallback = (
            bool(self._fallback_actions)
            and not has_py_pending
            and not has_web_pending
            and not py_running
            and not web_running
        )
        has_web_sources = bool(self._web_sources)
        self._generated_files = [p for p in self._generated_files if p.is_file()]
        has_files = bool(self._generated_files)

        self._pending_row.setVisible(py_running or has_py_pending)
        if py_running:
            self.lbl_pending.setText("Wykonywanie skryptu Python / zapis plików…")
            self.btn_preview_tools.setVisible(False)
            self.btn_run_tools.setVisible(False)
            self.btn_cancel_tools.setText("Zatrzymaj")
        elif has_py_pending:
            n_py = sum(1 for a in self._pending_actions if a.kind == "python")
            file_names = [a.filename for a in self._pending_actions if a.kind == "file"]
            desc: list[str] = []
            if n_py:
                desc.append(f"{n_py} skrypt Python")
            if file_names:
                desc.append(f"pliki: {', '.join(file_names)}")
            self.lbl_pending.setText(f"Model chce uruchomić/zapisać: {' · '.join(desc)}")
            self.btn_preview_tools.setVisible(True)
            self.btn_run_tools.setVisible(True)
            self.btn_cancel_tools.setText("Odrzuć")

        self._web_pending_row.setVisible(web_running or has_web_pending)
        if web_running:
            self.lbl_web_pending.setText("Wyszukiwanie / pobieranie stron z internetu…")
            self.btn_preview_web.setVisible(False)
            self.btn_run_web.setVisible(False)
            self.btn_cancel_web.setText("Anuluj")
        elif has_web_pending:
            items_desc = [
                f"{a.kind}:{a.target[:36] + '…' if len(a.target) > 36 else a.target}"
                for a in self._web_pending_actions[:3]
            ]
            self.lbl_web_pending.setText(f"Model chce sprawdzić w sieci: {', '.join(items_desc)}")
            self.btn_preview_web.setVisible(True)
            self.btn_run_web.setVisible(True)
            self.btn_cancel_web.setText("Odrzuć")

        self._fallback_row.setVisible(has_fallback)
        self._web_sources_row.setVisible(has_web_sources)
        self._files_row.setVisible(has_files)

        while self._web_sources_inner_lay.count():
            item = self._web_sources_inner_lay.takeAt(0)
            w = item.widget()
            if w is not None:
                w.deleteLater()

        for title, url in self._web_sources:
            short = (title[:31] + "…") if len(title) > 34 else title
            btn_src = QPushButton(f"🔗 {short}")
            btn_src.setObjectName("FileChipBtn")
            btn_src.setCursor(Qt.PointingHandCursor)
            btn_src.setToolTip(f"{title}\n{url}")
            btn_src.clicked.connect(lambda _=False, u=url: QDesktopServices.openUrl(QUrl(u)))
            self._web_sources_inner_lay.addWidget(btn_src)

        if has_web_sources:
            self._web_sources_inner_lay.addStretch()

        while self._files_inner_lay.count():
            item = self._files_inner_lay.takeAt(0)
            w = item.widget()
            if w is not None:
                w.deleteLater()

        for fp in self._generated_files:
            chip = QWidget()
            c_lay = QHBoxLayout(chip)
            c_lay.setContentsMargins(0, 0, 0, 0)
            c_lay.setSpacing(2)

            sz = _fmt_size(fp)
            label = f"{fp.name} ({sz})" if sz else fp.name
            btn_open = QPushButton(label)
            btn_open.setObjectName("FileChipBtn")
            btn_open.setCursor(Qt.PointingHandCursor)
            btn_open.setToolTip(f"Otwórz: {fp}")
            btn_open.clicked.connect(
                lambda _=False, p=fp: QDesktopServices.openUrl(QUrl.fromLocalFile(str(p)))
            )

            btn_reveal = QPushButton("📂")
            btn_reveal.setObjectName("FileChipBtn")
            btn_reveal.setFixedWidth(28)
            btn_reveal.setCursor(Qt.PointingHandCursor)
            btn_reveal.setToolTip("Pokaż w Eksploratorze")
            btn_reveal.clicked.connect(lambda _=False, p=fp: self._reveal_file(p))

            btn_save_as = QPushButton("💾")
            btn_save_as.setObjectName("FileChipBtn")
            btn_save_as.setFixedWidth(28)
            btn_save_as.setCursor(Qt.PointingHandCursor)
            btn_save_as.setToolTip("Zapisz jako… (np. do Pobrane)")
            btn_save_as.clicked.connect(lambda _=False, p=fp: self._save_file_as(p))

            c_lay.addWidget(btn_open)
            c_lay.addWidget(btn_reveal)
            c_lay.addWidget(btn_save_as)
            self._files_inner_lay.addWidget(chip)

        if has_files:
            self._files_inner_lay.addStretch()

        self.tool_panel.setVisible(
            py_running
            or has_py_pending
            or web_running
            or has_web_pending
            or has_fallback
            or has_web_sources
            or has_files
        )

    def _open_outputs_folder(self) -> None:
        out = self.py_cfg.output_dir
        out.mkdir(parents=True, exist_ok=True)
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(out)))

    def _reveal_file(self, path: Path) -> None:
        if os.name == "nt" and path.exists():
            try:
                subprocess.Popen(f'explorer.exe /select,"{path}"')
                return
            except Exception:
                pass
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(path.parent)))

    def _save_file_as(self, src: Path) -> None:
        if not src.is_file():
            QMessageBox.warning(self, "Brak pliku", f"Plik już nie istnieje:\n{src}")
            self._refresh_tool_panel()
            return
        downloads = Path.home() / "Downloads"
        start = str((downloads if downloads.is_dir() else src.parent) / src.name)
        chosen, _ = QFileDialog.getSaveFileName(self, "Zapisz plik jako…", start, "Wszystkie pliki (*.*)")
        if not chosen:
            return
        try:
            shutil.copy2(src, chosen)
            self._set_status(f"Zapisano kopię: {chosen}")
        except Exception as exc:
            QMessageBox.warning(self, "Błąd zapisu", str(exc))

    def closeEvent(self, event) -> None:
        self._shutting_down = True
        if self._tool_worker is not None:
            self._tool_worker.stop()
            if self._tool_worker.isRunning() and not self._tool_worker.wait(1500):
                self._tool_worker.terminate()
                self._tool_worker.wait(500)

        for w in [self._web_worker, *self._retired_web_workers]:
            if w is None:
                continue
            if hasattr(w, "stop"):
                w.stop()
            if w.isRunning() and not w.wait(1500):
                w.terminate()
                w.wait(500)

        self._sync_window_metrics_to_appearance()
        self.settings_mgr.save(self.cfg, self.appearance, self.files_cfg, self.py_cfg, self.web_cfg)
        self.runner.shutdown()
        super().closeEvent(event)