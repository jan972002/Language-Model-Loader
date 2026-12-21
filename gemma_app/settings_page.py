import shlex
from pathlib import Path
from typing import Callable

from PyQt5.QtCore import Qt, QUrl, pyqtSignal
from PyQt5.QtGui import QDesktopServices, QFont
from PyQt5.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDoubleSpinBox,
    QFileDialog,
    QFontComboBox,
    QFormLayout,
    QFrame,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QScrollArea,
    QSlider,
    QSpinBox,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from .config import (
    AppearanceSettings,
    DEFAULT_IMAGE_EXTS,
    DEFAULT_OUTPUT_DIR,
    DEFAULT_PYTHON_EXE,
    DEFAULT_SESSIONS_DIR,
    DEFAULT_TEMP_MEDIA_DIR,
    DEFAULT_TEXT_EXTS,
    FilesAndLimitsConfig,
    InferenceConfig,
    PythonToolsConfig,
    SETTINGS_FILE,
    SettingsManager,
    WebSearchConfig,
    normalize_exts,
)
from .python_tools import probe_python_env
from .storage import ChatMessage
from .theme import ACCENT_LABELS, THEME_LABELS
from .web_search import WebAction, WebReport, WebSearchWorker
from .widgets import MessageBubble

_SAMPLE_PREVIEW_MD = (
    "Oto przykładowy podgląd odpowiedzi z **formatowaniem**, `kodem inline` i kartą do kopiowania:\n\n"
    "```python\n"
    "def powitaj(imie: str) -> str:\n"
    '    """Zwraca krótkie powitanie."""\n'
    '    return f"Cześć, {imie}!"\n'
    "```\n\n"
    "1.  **Nagłówki i listy** — dobrze oddzielone i czytelne.\n"
    "2.  **Bloki kodu** — zawsze z przyciskiem **Kopiuj**."
)

_WEB_PROVIDER_LABELS: list[tuple[str, str]] = [
    ("auto", "Auto (DuckDuckGo → Wikipedia)"),
    ("duckduckgo", "DuckDuckGo (HTML / Lite)"),
    ("wikipedia", "Wikipedia API"),
    ("searxng", "Własny serwer SearXNG (JSON)"),
]


class SettingsPage(QFrame):

    settings_applied = pyqtSignal(object, object, object, object, object, bool)

    def __init__(
        self,
        cfg: InferenceConfig,
        appearance: AppearanceSettings,
        files_cfg: FilesAndLimitsConfig,
        py_cfg: PythonToolsConfig,
        web_cfg: WebSearchConfig,
        settings_path: Path = SETTINGS_FILE,
        get_window_metrics: Callable[[], tuple[int, int, bool, int, bool]] | None = None,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.setObjectName("SettingsPage")
        self._base_cfg = cfg
        self._base_app = appearance
        self._base_files = files_cfg
        self._base_py = py_cfg
        self._base_web = web_cfg
        self._settings_path = settings_path
        self._get_window_metrics = get_window_metrics
        self._test_web_worker: WebSearchWorker | None = None

        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)

        body = QVBoxLayout()
        body.setContentsMargins(20, 14, 20, 12)
        body.setSpacing(10)

        title = QLabel("Ustawienia aplikacji (wszystkie opcje konfiguracji)")
        title.setObjectName("HeaderTitle")
        hint = QLabel(
            "Wszystkie parametry modelu, wyglądu, okna, ekstraktorów plików, środowiska Pythona, "
            "internetu i ścieżek zapisują się w settings.json."
        )
        hint.setObjectName("SectionHint")
        hint.setWordWrap(True)
        body.addWidget(title)
        body.addWidget(hint)

        self.tabs = QTabWidget()
        self.tabs.setObjectName("SettingsTabs")
        self.tabs.addTab(self._wrap_scroll(self._build_model_tab()), "Model i parametry")
        self.tabs.addTab(self._wrap_scroll(self._build_appearance_tab()), "Wygląd i okno")
        self.tabs.addTab(self._wrap_scroll(self._build_files_tab()), "Pliki, obrazy i limity")
        self.tabs.addTab(self._wrap_scroll(self._build_python_tab()), "Python i wyjście")
        self.tabs.addTab(self._wrap_scroll(self._build_web_tab()), "Internet")
        self.tabs.addTab(self._wrap_scroll(self._build_paths_tab()), "Ścieżki i CLI")
        body.addWidget(self.tabs, 1)

        root.addLayout(body, 1)

        footer = QFrame()
        footer.setObjectName("SettingsFooter")
        f_lay = QHBoxLayout(footer)
        f_lay.setContentsMargins(20, 10, 20, 10)
        f_lay.setSpacing(8)

        self.btn_defaults = QPushButton("Przywróć domyślne")
        self.btn_defaults.setObjectName("DangerBtn")
        self.btn_revert = QPushButton("Cofnij zmiany")
        self.btn_apply = QPushButton("Zastosuj")
        self.btn_save_close = QPushButton("Zapisz i wróć do czatu")
        self.btn_save_close.setObjectName("PrimaryBtn")

        for b in (self.btn_defaults, self.btn_revert, self.btn_apply, self.btn_save_close):
            b.setCursor(Qt.PointingHandCursor)

        f_lay.addWidget(self.btn_defaults)
        f_lay.addStretch()
        f_lay.addWidget(self.btn_revert)
        f_lay.addWidget(self.btn_apply)
        f_lay.addWidget(self.btn_save_close)
        root.addWidget(footer)

        self.btn_defaults.clicked.connect(self._restore_defaults)
        self.btn_revert.clicked.connect(
            lambda: self.load_settings(
                self._base_cfg,
                self._base_app,
                self._base_files,
                self._base_py,
                self._base_web,
            )
        )
        self.btn_apply.clicked.connect(lambda: self._emit_apply(return_to_chat=False))
        self.btn_save_close.clicked.connect(lambda: self._emit_apply(return_to_chat=True))

        self.load_settings(cfg, appearance, files_cfg, py_cfg, web_cfg)

    @staticmethod
    def _wrap_scroll(widget: QWidget) -> QScrollArea:
        sc = QScrollArea()
        sc.setObjectName("SettingsScroll")
        sc.setWidgetResizable(True)
        widget.setObjectName("SettingsScrollBody")
        widget.setAttribute(Qt.WA_StyledBackground, True)
        sc.setWidget(widget)
        return sc

    def _build_model_tab(self) -> QWidget:
        w = QWidget()
        lay = QVBoxLayout(w)
        lay.setContentsMargins(16, 12, 16, 16)
        lay.setSpacing(12)

        grp_gen = QGroupBox("Długość, kontekst i akceleracja GPU")
        form_gen = QFormLayout(grp_gen)
        form_gen.setSpacing(10)

        self.spin_max_tokens = QSpinBox()
        self.spin_max_tokens.setRange(64, 16384)
        self.spin_max_tokens.setSingleStep(128)

        self.spin_ctx = QSpinBox()
        self.spin_ctx.setRange(512, 65536)
        self.spin_ctx.setSingleStep(512)

        self.spin_ngl = QSpinBox()
        self.spin_ngl.setRange(0, 999)

        self.spin_history = QSpinBox()
        self.spin_history.setRange(0, 100)

        self.chk_no_mmproj_offload = QCheckBox("Nie wrzucaj mmproj na GPU (--no-mmproj-offload)")

        form_gen.addRow("Max tokens (-n):", self.spin_max_tokens)
        form_gen.addRow("Rozmiar kontekstu (-c):", self.spin_ctx)
        form_gen.addRow("Warstwy GPU (-ngl):", self.spin_ngl)
        form_gen.addRow("Liczba wiadomości historii:", self.spin_history)
        form_gen.addRow("Wizja / VRAM:", self.chk_no_mmproj_offload)
        lay.addWidget(grp_gen)

        grp_samp = QGroupBox("Próbkowanie (sampling)")
        form_s = QFormLayout(grp_samp)
        form_s.setSpacing(10)

        self.chk_sampling = QCheckBox("Przekazuj parametry próbkowania do CLI (odznacz = domyślne CLI)")
        form_s.addRow("", self.chk_sampling)

        self.sld_temp, self.spin_temp = self._make_float_slider(0.0, 2.0, 0.05, 100)
        self.sld_top_p, self.spin_top_p = self._make_float_slider(0.05, 1.0, 0.05, 100)

        self.spin_top_k = QSpinBox()
        self.spin_top_k.setRange(0, 200)

        self.spin_repeat = QDoubleSpinBox()
        self.spin_repeat.setRange(1.0, 2.0)
        self.spin_repeat.setSingleStep(0.05)
        self.spin_repeat.setDecimals(2)

        self.spin_seed = QSpinBox()
        self.spin_seed.setRange(-1, 2_147_483_647)

        self.spin_threads = QSpinBox()
        self.spin_threads.setRange(0, 128)

        form_s.addRow("Temperature (--temp):", self._pair(self.sld_temp, self.spin_temp))
        form_s.addRow("Top-P (--top-p):", self._pair(self.sld_top_p, self.spin_top_p))
        form_s.addRow("Top-K (--top-k):", self.spin_top_k)
        form_s.addRow("Repeat penalty (--repeat-penalty):", self.spin_repeat)
        form_s.addRow("Seed (-s, -1 = losowy):", self.spin_seed)
        form_s.addRow("Wątki CPU (-t, 0 = auto):", self.spin_threads)

        self.chk_sampling.toggled.connect(self._toggle_sampling_fields)
        lay.addWidget(grp_samp)

        grp_sys = QGroupBox("System prompt")
        sys_lay = QVBoxLayout(grp_sys)
        self.ed_sys_prompt = QPlainTextEdit()
        self.ed_sys_prompt.setObjectName("SysPromptEdit")
        self.ed_sys_prompt.setFixedHeight(112)
        sys_lay.addWidget(self.ed_sys_prompt)
        lay.addWidget(grp_sys)

        lay.addStretch()
        return w

    def _build_appearance_tab(self) -> QWidget:
        w = QWidget()
        lay = QVBoxLayout(w)
        lay.setContentsMargins(16, 12, 16, 16)
        lay.setSpacing(12)

        grp_colors = QGroupBox("Motyw i kolory")
        form_c = QFormLayout(grp_colors)
        form_c.setSpacing(10)

        self.combo_theme = QComboBox()
        for key, label in THEME_LABELS.items():
            self.combo_theme.addItem(label, key)

        self.combo_accent = QComboBox()
        for key, label in ACCENT_LABELS.items():
            self.combo_accent.addItem(label, key)

        form_c.addRow("Motyw kolorystyczny:", self.combo_theme)
        form_c.addRow("Kolor akcentu:", self.combo_accent)
        lay.addWidget(grp_colors)

        grp_fonts = QGroupBox("Czcionki i skalowanie interfejsu")
        form_f = QFormLayout(grp_fonts)
        form_f.setSpacing(10)

        self.font_ui = QFontComboBox()
        self.spin_ui_sz = QSpinBox()
        self.spin_ui_sz.setRange(9, 20)
        self.spin_ui_sz.setSuffix(" px")

        self.spin_chat_sz = QSpinBox()
        self.spin_chat_sz.setRange(10, 24)
        self.spin_chat_sz.setSuffix(" px")

        self.font_code = QFontComboBox()
        self.font_code.setFontFilters(QFontComboBox.MonospacedFonts)
        self.spin_code_sz = QSpinBox()
        self.spin_code_sz.setRange(9, 22)
        self.spin_code_sz.setSuffix(" px")

        form_f.addRow("Czcionka interfejsu:", self.font_ui)
        form_f.addRow("Rozmiar czcionki UI:", self.spin_ui_sz)
        form_f.addRow("Rozmiar tekstu czatu:", self.spin_chat_sz)
        form_f.addRow("Czcionka bloków kodu:", self.font_code)
        form_f.addRow("Rozmiar czcionki kodu:", self.spin_code_sz)
        lay.addWidget(grp_fonts)

        grp_layout = QGroupBox("Układ czatu i zachowanie")
        form_l = QFormLayout(grp_layout)
        form_l.setSpacing(10)

        self.sld_width = QSlider(Qt.Horizontal)
        self.sld_width.setRange(0, 2000)
        self.sld_width.setSingleStep(40)
        self.spin_width = QSpinBox()
        self.spin_width.setRange(0, 2000)
        self.spin_width.setSingleStep(40)
        self.spin_width.setSpecialValueText("Pełna szerokość")
        self.spin_width.setSuffix(" px")

        self.sld_width.valueChanged.connect(self._sync_int(self.spin_width))
        self.spin_width.valueChanged.connect(self._sync_int(self.sld_width))

        self.spin_radius = QSpinBox()
        self.spin_radius.setRange(0, 28)
        self.spin_radius.setSuffix(" px")

        self.chk_compact = QCheckBox("Kompaktowe odstępy (Compact mode)")
        self.chk_highlight = QCheckBox("Kolorowanie składni w blokach kodu")
        self.chk_wrap_code = QCheckBox("Zawijaj długie linie w blokach kodu")
        self.chk_timestamps = QCheckBox("Pokazuj godzinę przy wiadomościach")
        self.chk_autoscroll = QCheckBox("Auto-przewijanie podczas generowania")

        form_l.addRow("Max szerokość kolumny:", self._pair(self.sld_width, self.spin_width))
        form_l.addRow("Zaokrąglenie dymków:", self.spin_radius)
        form_l.addRow("", self.chk_compact)
        form_l.addRow("", self.chk_highlight)
        form_l.addRow("", self.chk_wrap_code)
        form_l.addRow("", self.chk_timestamps)
        form_l.addRow("", self.chk_autoscroll)
        lay.addWidget(grp_layout)

        grp_win = QGroupBox("Okno i panel boczny")
        form_w = QFormLayout(grp_win)
        form_w.setSpacing(10)

        self.chk_show_sidebar = QCheckBox("Pokazuj lewy panel z listą rozmów")
        self.spin_sidebar_w = QSpinBox()
        self.spin_sidebar_w.setRange(190, 460)
        self.spin_sidebar_w.setSuffix(" px")

        self.spin_win_w = QSpinBox()
        self.spin_win_w.setRange(720, 7680)
        self.spin_win_w.setSuffix(" px")

        self.spin_win_h = QSpinBox()
        self.spin_win_h.setRange(520, 4320)
        self.spin_win_h.setSuffix(" px")

        self.chk_win_max = QCheckBox("Uruchamiaj okno zmaksymalizowane")

        btn_capture_win = QPushButton("Pobierz obecne wymiary okna")
        btn_capture_win.setCursor(Qt.PointingHandCursor)
        btn_capture_win.clicked.connect(self._capture_current_window_metrics)

        form_w.addRow("", self.chk_show_sidebar)
        form_w.addRow("Szerokość panelu bocznego:", self.spin_sidebar_w)
        form_w.addRow("Szerokość okna:", self.spin_win_w)
        form_w.addRow("Wysokość okna:", self.spin_win_h)
        form_w.addRow("", self.chk_win_max)
        form_w.addRow("", btn_capture_win)
        lay.addWidget(grp_win)

        grp_prev = QGroupBox("Podgląd formatowania (kliknij „Zastosuj”, aby odświeżyć)")
        p_lay = QVBoxLayout(grp_prev)
        self._preview_bubble = MessageBubble(
            ChatMessage(role="assistant", text=_SAMPLE_PREVIEW_MD, timestamp="12:34"),
            self._base_app,
        )
        p_lay.addWidget(self._preview_bubble)
        lay.addWidget(grp_prev)

        lay.addStretch()
        return w

    def _build_files_tab(self) -> QWidget:
        w = QWidget()
        lay = QVBoxLayout(w)
        lay.setContentsMargins(16, 12, 16, 16)
        lay.setSpacing(12)

        grp_media = QGroupBox("Obrazy i PDF (wizja + tekst)")
        form_m = QFormLayout(grp_media)
        form_m.setSpacing(10)

        self.spin_img_side = QSpinBox()
        self.spin_img_side.setRange(256, 4096)
        self.spin_img_side.setSingleStep(64)
        self.spin_img_side.setSuffix(" px")

        self.spin_pdf_render_pages = QSpinBox()
        self.spin_pdf_render_pages.setRange(0, 20)
        self.spin_pdf_render_pages.setSpecialValueText("0 (wyłączone)")
        self.spin_pdf_render_pages.setSuffix(" str.")

        self.spin_pdf_text_pages = QSpinBox()
        self.spin_pdf_text_pages.setRange(1, 500)
        self.spin_pdf_text_pages.setSuffix(" str.")

        self.spin_pdf_scan_thresh = QSpinBox()
        self.spin_pdf_scan_thresh.setRange(0, 5000)
        self.spin_pdf_scan_thresh.setSuffix(" zn.")

        form_m.addRow("Max bok obrazu po konwersji:", self.spin_img_side)
        form_m.addRow("PDF: max stron skanu jako PNG:", self.spin_pdf_render_pages)
        form_m.addRow("PDF: max stron do odczytu tekstu:", self.spin_pdf_text_pages)
        form_m.addRow("PDF: próg wykrycia skanu:", self.spin_pdf_scan_thresh)
        lay.addWidget(grp_media)

        grp_budgets = QGroupBox("Budżety promptu, historii i estymacja tokenów")
        form_b = QFormLayout(grp_budgets)
        form_b.setSpacing(10)

        self.spin_max_text_file = QSpinBox()
        self.spin_max_text_file.setRange(500, 200_000)
        self.spin_max_text_file.setSingleStep(1000)
        self.spin_max_text_file.setSuffix(" zn.")

        self.spin_max_hist_chars = QSpinBox()
        self.spin_max_hist_chars.setRange(0, 100_000)
        self.spin_max_hist_chars.setSingleStep(500)
        self.spin_max_hist_chars.setSuffix(" zn.")

        self.spin_max_total_prompt = QSpinBox()
        self.spin_max_total_prompt.setRange(1000, 300_000)
        self.spin_max_total_prompt.setSingleStep(1000)
        self.spin_max_total_prompt.setSuffix(" zn.")

        self.spin_max_file_read = QSpinBox()
        self.spin_max_file_read.setRange(10_000, 200_000_000)
        self.spin_max_file_read.setSingleStep(500_000)
        self.spin_max_file_read.setSuffix(" zn.")

        self.spin_chars_per_token = QDoubleSpinBox()
        self.spin_chars_per_token.setRange(0.5, 8.0)
        self.spin_chars_per_token.setSingleStep(0.1)
        self.spin_chars_per_token.setDecimals(2)

        self.spin_tokens_per_image = QSpinBox()
        self.spin_tokens_per_image.setRange(50, 4096)
        self.spin_tokens_per_image.setSingleStep(50)
        self.spin_tokens_per_image.setSuffix(" tok.")

        form_b.addRow("Max znaków z załączonego pliku w prompcie:", self.spin_max_text_file)
        form_b.addRow("Max znaków historii w prompcie:", self.spin_max_hist_chars)
        form_b.addRow("Max łączna długość promptu:", self.spin_max_total_prompt)
        form_b.addRow("Twardy limit odczytu pliku:", self.spin_max_file_read)
        form_b.addRow("Estymacja: znaków na token:", self.spin_chars_per_token)
        form_b.addRow("Estymacja: tokenów na 1 obraz:", self.spin_tokens_per_image)
        lay.addWidget(grp_budgets)

        grp_ext = QGroupBox("Limity parserów (HTML, tabele, archiwa, bajty)")
        form_x = QFormLayout(grp_ext)
        form_x.setSpacing(10)

        self.spin_max_html_bytes = QSpinBox()
        self.spin_max_html_bytes.setRange(100_000, 100_000_000)
        self.spin_max_html_bytes.setSingleStep(500_000)
        self.spin_max_html_bytes.setSuffix(" B")

        self.spin_max_raw_bytes = QSpinBox()
        self.spin_max_raw_bytes.setRange(10_000, 50_000_000)
        self.spin_max_raw_bytes.setSingleStep(100_000)
        self.spin_max_raw_bytes.setSuffix(" B")

        self.spin_max_table_rows = QSpinBox()
        self.spin_max_table_rows.setRange(10, 5000)
        self.spin_max_table_rows.setSingleStep(50)

        self.spin_max_table_cols = QSpinBox()
        self.spin_max_table_cols.setRange(2, 200)

        self.spin_max_archive_entries = QSpinBox()
        self.spin_max_archive_entries.setRange(10, 2000)
        self.spin_max_archive_entries.setSingleStep(20)

        form_x.addRow("Max rozmiar odczytu HTML/MHTML:", self.spin_max_html_bytes)
        form_x.addRow("Max rozmiar plików tekstowych/CSV/EML:", self.spin_max_raw_bytes)
        form_x.addRow("Max wierszy tabeli (Excel/CSV/Parquet):", self.spin_max_table_rows)
        form_x.addRow("Max kolumn tabeli (Excel/CSV):", self.spin_max_table_cols)
        form_x.addRow("Max wpisów listy z ZIP/TAR:", self.spin_max_archive_entries)
        lay.addWidget(grp_ext)

        grp_types = QGroupBox("Rozszerzenia plików (rozdzielane przecinkami)")
        t_lay = QVBoxLayout(grp_types)
        t_lay.setSpacing(8)

        lbl_img = QLabel("Rozszerzenia traktowane jako obrazy (dla + Zdjęcie i przeciągania):")
        lbl_img.setObjectName("SectionHint")
        self.ed_img_exts = QLineEdit()
        self.ed_img_exts.setPlaceholderText(", ".join(DEFAULT_IMAGE_EXTS))

        lbl_txt = QLabel("Rozszerzenia dokumentów / tekstu (preset filtra + Plik):")
        lbl_txt.setObjectName("SectionHint")
        self.ed_text_exts = QPlainTextEdit()
        self.ed_text_exts.setObjectName("SysPromptEdit")
        self.ed_text_exts.setFixedHeight(92)
        self.ed_text_exts.setPlaceholderText(", ".join(DEFAULT_TEXT_EXTS))

        t_lay.addWidget(lbl_img)
        t_lay.addWidget(self.ed_img_exts)
        t_lay.addWidget(lbl_txt)
        t_lay.addWidget(self.ed_text_exts)
        lay.addWidget(grp_types)

        lay.addStretch()
        return w

    def _build_python_tab(self) -> QWidget:
        w = QWidget()
        lay = QVBoxLayout(w)
        lay.setContentsMargins(16, 12, 16, 16)
        lay.setSpacing(12)

        grp_env = QGroupBox("Środowisko Python i folder plików do pobrania")
        form_e = QFormLayout(grp_env)
        form_e.setSpacing(10)

        self.chk_py_enabled = QCheckBox("Włącz narzędzia Python (bloki ```python-run i ```file:nazwa.ext)")
        self.ed_py_exe = QLineEdit()
        self.ed_py_output_dir = QLineEdit()

        exe_row = QWidget()
        exe_lay = QHBoxLayout(exe_row)
        exe_lay.setContentsMargins(0, 0, 0, 0)
        exe_lay.setSpacing(6)
        btn_pick_py = QPushButton("Przeglądaj…")
        btn_cur_py = QPushButton("Bieżący")
        btn_probe_py = QPushButton("Sprawdź biblioteki")
        for b in (btn_pick_py, btn_cur_py, btn_probe_py):
            b.setCursor(Qt.PointingHandCursor)
        btn_pick_py.clicked.connect(lambda: self._browse_file(self.ed_py_exe, "Wskaż python.exe"))
        btn_cur_py.clicked.connect(lambda: self.ed_py_exe.setText(str(DEFAULT_PYTHON_EXE)))
        btn_probe_py.clicked.connect(self._probe_python)
        exe_lay.addWidget(self.ed_py_exe, 1)
        exe_lay.addWidget(btn_pick_py)
        exe_lay.addWidget(btn_cur_py)
        exe_lay.addWidget(btn_probe_py)

        form_e.addRow("", self.chk_py_enabled)
        form_e.addRow("Interpreter python.exe:", exe_row)
        form_e.addRow(
            "Folder wyjściowy (pliki do pobrania):",
            self._dir_row(self.ed_py_output_dir, "Wybierz folder wyjściowy"),
        )
        lay.addWidget(grp_env)

        grp_exec = QGroupBox("Zachowanie, bezpieczeństwo i limity")
        form_x = QFormLayout(grp_exec)
        form_x.setSpacing(10)

        self.chk_py_auto_run = QCheckBox(
            "Automatycznie uruchamiaj bloki ```python-run bez pytania (na własne ryzyko)"
        )
        self.chk_py_auto_save = QCheckBox(
            "Automatycznie zapisuj bezpieczne pliki tekstowe (```file:nazwa.ext)"
        )
        self.chk_py_auto_feedback = QCheckBox(
            "Odsyłaj wynik stdout/błędy z powrotem do modelu (auto-naprawa i podsumowanie)"
        )

        self.spin_py_max_steps = QSpinBox()
        self.spin_py_max_steps.setRange(1, 10)

        self.spin_py_timeout = QSpinBox()
        self.spin_py_timeout.setRange(5, 300)
        self.spin_py_timeout.setSuffix(" s")

        self.spin_py_max_stdout = QSpinBox()
        self.spin_py_max_stdout.setRange(500, 20_000)
        self.spin_py_max_stdout.setSingleStep(500)
        self.spin_py_max_stdout.setSuffix(" zn.")

        self.spin_py_max_files = QSpinBox()
        self.spin_py_max_files.setRange(1, 100)

        self.spin_py_max_file_bytes = QSpinBox()
        self.spin_py_max_file_bytes.setRange(10_000, 20_000_000)
        self.spin_py_max_file_bytes.setSingleStep(100_000)
        self.spin_py_max_file_bytes.setSuffix(" B")

        warn = QLabel(
            "Uwaga: skrypty uruchamiają się lokalnie na Twoim koncie Windows (bez kontenera/VM). "
            "Zostaw wyłączone auto-uruchamianie, jeśli chcesz najpierw podejrzeć kod przed kliknięciem „Wykonaj”."
        )
        warn.setObjectName("SectionHint")
        warn.setWordWrap(True)

        form_x.addRow("", self.chk_py_auto_run)
        form_x.addRow("", self.chk_py_auto_save)
        form_x.addRow("", self.chk_py_auto_feedback)
        form_x.addRow("Max automatycznych kroków/poprawek:", self.spin_py_max_steps)
        form_x.addRow("Timeout skryptu:", self.spin_py_timeout)
        form_x.addRow("Max znaków outputu dla modelu:", self.spin_py_max_stdout)
        form_x.addRow("Max wykrywanych plików na turę:", self.spin_py_max_files)
        form_x.addRow("Max rozmiar pliku ```file:...:", self.spin_py_max_file_bytes)
        form_x.addRow("", warn)
        lay.addWidget(grp_exec)

        grp_instr = QGroupBox("Dodatkowe wskazówki dla trybu Python (opcjonalne)")
        i_lay = QVBoxLayout(grp_instr)
        self.ed_py_extra_instr = QPlainTextEdit()
        self.ed_py_extra_instr.setObjectName("SysPromptEdit")
        self.ed_py_extra_instr.setFixedHeight(84)
        self.ed_py_extra_instr.setPlaceholderText(
            "np. Do PDF używaj ReportLab z polskimi czcionkami DejaVu, wykresy zapisuj jako 150 DPI."
        )
        i_lay.addWidget(self.ed_py_extra_instr)
        lay.addWidget(grp_instr)

        lay.addStretch()
        return w

    def _build_web_tab(self) -> QWidget:
        w = QWidget()
        lay = QVBoxLayout(w)
        lay.setContentsMargins(16, 12, 16, 16)
        lay.setSpacing(12)

        grp_src = QGroupBox("Wyszukiwarka i źródła")
        form_s = QFormLayout(grp_src)
        form_s.setSpacing(10)

        self.chk_web_enabled = QCheckBox(
            "Włącz wyszukiwanie w internecie (bloki ```web-search i ```web-fetch)"
        )

        self.combo_web_provider = QComboBox()
        for key, label in _WEB_PROVIDER_LABELS:
            self.combo_web_provider.addItem(label, key)

        self.ed_web_region = QLineEdit()
        self.ed_web_region.setPlaceholderText("np. pl-pl, en-us (puste = domyślne)")

        self.ed_web_searxng = QLineEdit()
        self.ed_web_searxng.setPlaceholderText("np. http://127.0.0.1:8080 (tylko dla SearXNG)")

        test_row = QWidget()
        t_lay = QHBoxLayout(test_row)
        t_lay.setContentsMargins(0, 0, 0, 0)
        t_lay.setSpacing(8)
        self.btn_test_web = QPushButton("Testuj wyszukiwanie")
        self.btn_test_web.setCursor(Qt.PointingHandCursor)
        self.btn_test_web.clicked.connect(self._test_web_search)
        lbl_test_hint = QLabel("Sprawdza połączenie z wybranym dostawcą (zapytanie testowe).")
        lbl_test_hint.setObjectName("SectionHint")
        t_lay.addWidget(self.btn_test_web)
        t_lay.addWidget(lbl_test_hint, 1)

        form_s.addRow("", self.chk_web_enabled)
        form_s.addRow("Dostawca:", self.combo_web_provider)
        form_s.addRow("Region / język:", self.ed_web_region)
        form_s.addRow("URL SearXNG:", self.ed_web_searxng)
        form_s.addRow("", test_row)
        lay.addWidget(grp_src)

        grp_auto = QGroupBox("Zachowanie i automatyzacja")
        form_a = QFormLayout(grp_auto)
        form_a.setSpacing(10)

        self.chk_web_auto_run = QCheckBox(
            "Automatycznie uruchamiaj ```web-search i ```web-fetch zwrócone przez model"
        )
        self.chk_web_auto_feedback = QCheckBox(
            "Automatycznie odsyłaj znalezione wyniki z powrotem do modelu"
        )
        self.chk_web_presearch = QCheckBox(
            "Tryb Pre-search: wyszukuj w internecie PRZED każdym pytaniem (możesz przełączać też w czacie)"
        )
        self.spin_web_max_steps = QSpinBox()
        self.spin_web_max_steps.setRange(1, 10)

        form_a.addRow("", self.chk_web_auto_run)
        form_a.addRow("", self.chk_web_auto_feedback)
        form_a.addRow("", self.chk_web_presearch)
        form_a.addRow("Max automatycznych kroków sieciowych:", self.spin_web_max_steps)
        lay.addWidget(grp_auto)

        grp_lim = QGroupBox("Limity pobierania i kontekstu")
        form_l = QFormLayout(grp_lim)
        form_l.setSpacing(10)

        self.spin_web_max_results = QSpinBox()
        self.spin_web_max_results.setRange(1, 15)

        self.spin_web_fetch_top = QSpinBox()
        self.spin_web_fetch_top.setRange(0, 5)
        self.spin_web_fetch_top.setSpecialValueText("0 (tylko tytuły i opisy)")

        self.spin_web_timeout = QSpinBox()
        self.spin_web_timeout.setRange(3, 60)
        self.spin_web_timeout.setSuffix(" s")

        self.spin_web_max_fetch_bytes = QSpinBox()
        self.spin_web_max_fetch_bytes.setRange(10_000, 20_000_000)
        self.spin_web_max_fetch_bytes.setSingleStep(100_000)
        self.spin_web_max_fetch_bytes.setSuffix(" B")

        self.spin_web_max_page_chars = QSpinBox()
        self.spin_web_max_page_chars.setRange(300, 50_000)
        self.spin_web_max_page_chars.setSingleStep(500)
        self.spin_web_max_page_chars.setSuffix(" zn.")

        self.spin_web_max_total_chars = QSpinBox()
        self.spin_web_max_total_chars.setRange(500, 50_000)
        self.spin_web_max_total_chars.setSingleStep(500)
        self.spin_web_max_total_chars.setSuffix(" zn.")

        form_l.addRow("Max wyników wyszukiwania:", self.spin_web_max_results)
        form_l.addRow("Pobieraj treść pierwszych N stron:", self.spin_web_fetch_top)
        form_l.addRow("Timeout HTTP:", self.spin_web_timeout)
        form_l.addRow("Max rozmiar odpowiedzi HTTP:", self.spin_web_max_fetch_bytes)
        form_l.addRow("Max znaków z jednej strony:", self.spin_web_max_page_chars)
        form_l.addRow("Max łączna długość wyników dla modelu:", self.spin_web_max_total_chars)
        lay.addWidget(grp_lim)

        grp_instr = QGroupBox("Dodatkowe wskazówki dla trybu Internet (opcjonalne)")
        i_lay = QVBoxLayout(grp_instr)
        self.ed_web_extra_instr = QPlainTextEdit()
        self.ed_web_extra_instr.setObjectName("SysPromptEdit")
        self.ed_web_extra_instr.setFixedHeight(80)
        self.ed_web_extra_instr.setPlaceholderText(
            "np. Przy pytaniach o ceny i pogodę zawsze sprawdzaj Polskę."
        )
        i_lay.addWidget(self.ed_web_extra_instr)
        lay.addWidget(grp_instr)

        lay.addStretch()
        return w

    def _build_paths_tab(self) -> QWidget:
        w = QWidget()
        lay = QVBoxLayout(w)
        lay.setContentsMargins(16, 12, 16, 16)
        lay.setSpacing(12)

        grp_p = QGroupBox("Binarki i pliki modelu")
        form_p = QFormLayout(grp_p)
        form_p.setSpacing(10)

        self.ed_cli = QLineEdit()
        self.ed_model = QLineEdit()
        self.ed_mmproj = QLineEdit()
        self.combo_flag = QComboBox()
        self.combo_flag.setEditable(True)
        self.combo_flag.addItems(["--image", "--file"])
        self.ed_extra_args = QLineEdit()
        self.ed_extra_args.setPlaceholderText("np. --flash-attn lub inne flagi llama-mtmd-cli")

        form_p.addRow("llama-mtmd-cli.exe:", self._path_row(self.ed_cli, "Wskaż llama-mtmd-cli.exe"))
        form_p.addRow("Model GGUF:", self._path_row(self.ed_model, "Wskaż model .gguf"))
        form_p.addRow("mmproj GGUF (wymagany):", self._path_row(self.ed_mmproj, "Wskaż mmproj .gguf"))
        form_p.addRow("Flaga obrazu:", self.combo_flag)
        form_p.addRow("Dodatkowe flagi CLI:", self.ed_extra_args)
        lay.addWidget(grp_p)

        grp_dirs = QGroupBox("Foldery robocze aplikacji")
        form_d = QFormLayout(grp_dirs)
        form_d.setSpacing(10)

        self.ed_sessions_dir = QLineEdit()
        self.ed_temp_dir = QLineEdit()

        form_d.addRow(
            "Folder sesji (historia JSON):",
            self._dir_row(self.ed_sessions_dir, "Wybierz folder sesji"),
        )
        form_d.addRow(
            "Folder cache mediów (PNG/PDF):",
            self._dir_row(self.ed_temp_dir, "Wybierz folder tymczasowy mediów", allow_clean=True),
        )
        lay.addWidget(grp_dirs)

        grp_cfg = QGroupBox("Plik konfiguracyjny (settings.json)")
        form_cfg = QFormLayout(grp_cfg)
        form_cfg.setSpacing(10)

        cfg_row = QHBoxLayout()
        lbl_settings = QLabel(str(self._settings_path))
        lbl_settings.setObjectName("SectionHint")
        lbl_settings.setTextInteractionFlags(Qt.TextSelectableByMouse)

        btn_open_cfg_dir = QPushButton("Otwórz folder")
        btn_export = QPushButton("Eksportuj JSON…")
        btn_import = QPushButton("Importuj JSON…")
        for b in (btn_open_cfg_dir, btn_export, btn_import):
            b.setCursor(Qt.PointingHandCursor)

        btn_open_cfg_dir.clicked.connect(
            lambda: QDesktopServices.openUrl(QUrl.fromLocalFile(str(self._settings_path.parent)))
        )
        btn_export.clicked.connect(self._export_json)
        btn_import.clicked.connect(self._import_json)

        cfg_row.addWidget(lbl_settings, 1)
        cfg_row.addWidget(btn_open_cfg_dir)
        cfg_row.addWidget(btn_export)
        cfg_row.addWidget(btn_import)
        form_cfg.addRow("Plik startowy:", cfg_row)
        lay.addWidget(grp_cfg)

        lay.addStretch()
        return w

    def _toggle_sampling_fields(self, enabled: bool) -> None:
        for widget in (
            self.sld_temp, self.spin_temp,
            self.sld_top_p, self.spin_top_p,
            self.spin_top_k, self.spin_repeat,
            self.spin_seed, self.spin_threads,
        ):
            widget.setEnabled(enabled)

    @staticmethod
    def _sync_int(target: QSpinBox | QSlider):
        def _handler(val: int) -> None:
            target.blockSignals(True)
            target.setValue(val)
            target.blockSignals(False)
        return _handler

    @staticmethod
    def _make_float_slider(lo: float, hi: float, step: float, scale: int) -> tuple[QSlider, QDoubleSpinBox]:
        sld = QSlider(Qt.Horizontal)
        sld.setRange(int(round(lo * scale)), int(round(hi * scale)))
        sld.setSingleStep(max(1, int(round(step * scale))))

        sp = QDoubleSpinBox()
        sp.setRange(lo, hi)
        sp.setSingleStep(step)
        sp.setDecimals(2)

        def _from_sld(v: int) -> None:
            sp.blockSignals(True)
            sp.setValue(v / scale)
            sp.blockSignals(False)

        def _from_sp(v: float) -> None:
            sld.blockSignals(True)
            sld.setValue(int(round(v * scale)))
            sld.blockSignals(False)

        sld.valueChanged.connect(_from_sld)
        sp.valueChanged.connect(_from_sp)
        return sld, sp

    @staticmethod
    def _pair(slider: QSlider, spin: QWidget) -> QWidget:
        w = QWidget()
        lay = QHBoxLayout(w)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(10)
        lay.addWidget(slider, 1)
        lay.addWidget(spin)
        return w

    def _path_row(self, line_edit: QLineEdit, title: str) -> QWidget:
        w = QWidget()
        lay = QHBoxLayout(w)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(6)
        btn = QPushButton("Przeglądaj...")
        btn.setCursor(Qt.PointingHandCursor)
        btn.clicked.connect(lambda: self._browse_file(line_edit, title))
        lay.addWidget(line_edit, 1)
        lay.addWidget(btn)
        return w

    def _dir_row(self, line_edit: QLineEdit, title: str, allow_clean: bool = False) -> QWidget:
        w = QWidget()
        lay = QHBoxLayout(w)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(6)
        btn_pick = QPushButton("Wybierz…")
        btn_open = QPushButton("Otwórz")
        for b in (btn_pick, btn_open):
            b.setCursor(Qt.PointingHandCursor)
        btn_pick.clicked.connect(lambda: self._browse_dir(line_edit, title))
        btn_open.clicked.connect(lambda: self._open_dir(line_edit.text()))
        lay.addWidget(line_edit, 1)
        lay.addWidget(btn_pick)
        lay.addWidget(btn_open)
        if allow_clean:
            btn_clean = QPushButton("Wyczyść cache")
            btn_clean.setCursor(Qt.PointingHandCursor)
            btn_clean.clicked.connect(self._clean_temp_media)
            lay.addWidget(btn_clean)
        return w

    def _browse_file(self, line_edit: QLineEdit, title: str) -> None:
        start_dir = str(Path(line_edit.text()).parent) if line_edit.text() else ""
        chosen, _ = QFileDialog.getOpenFileName(self, title, start_dir, "Wszystkie pliki (*.*)")
        if chosen:
            line_edit.setText(chosen)

    def _browse_dir(self, line_edit: QLineEdit, title: str) -> None:
        start_dir = line_edit.text().strip()
        chosen = QFileDialog.getExistingDirectory(self, title, start_dir)
        if chosen:
            line_edit.setText(chosen)

    def _open_dir(self, path_str: str) -> None:
        p = Path(path_str.strip()) if path_str.strip() else DEFAULT_SESSIONS_DIR
        p.mkdir(parents=True, exist_ok=True)
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(p)))

    def _probe_python(self) -> None:
        exe = Path(self.ed_py_exe.text().strip() or str(DEFAULT_PYTHON_EXE))
        QMessageBox.information(self, "Środowisko Python", probe_python_env(exe))

    def _collect_web_cfg(self) -> WebSearchConfig:
        return WebSearchConfig(
            enabled=self.chk_web_enabled.isChecked(),
            provider=str(self.combo_web_provider.currentData() or "auto"),
            auto_run=self.chk_web_auto_run.isChecked(),
            auto_feedback=self.chk_web_auto_feedback.isChecked(),
            presearch_enabled=self.chk_web_presearch.isChecked(),
            max_auto_steps=self.spin_web_max_steps.value(),
            region=self.ed_web_region.text().strip(),
            max_results=self.spin_web_max_results.value(),
            fetch_top_pages=self.spin_web_fetch_top.value(),
            timeout_sec=self.spin_web_timeout.value(),
            max_fetch_bytes=self.spin_web_max_fetch_bytes.value(),
            max_page_chars=self.spin_web_max_page_chars.value(),
            max_total_chars=self.spin_web_max_total_chars.value(),
            searxng_url=self.ed_web_searxng.text().strip(),
            extra_instruction=self.ed_web_extra_instr.toPlainText().strip(),
        )

    def _test_web_search(self) -> None:
        if self._test_web_worker is not None:
            return
        test_cfg = self._collect_web_cfg()
        if test_cfg.provider == "searxng" and not test_cfg.searxng_url:
            QMessageBox.warning(self, "Test wyszukiwania", "Podaj adres URL serwera SearXNG.")
            return
        test_cfg.fetch_top_pages = 0
        test_cfg.max_results = min(test_cfg.max_results, 3)
        test_cfg.timeout_sec = min(test_cfg.timeout_sec, 10)

        self.btn_test_web.setEnabled(False)
        self.btn_test_web.setText("Sprawdzanie…")
        worker = WebSearchWorker(
            actions=[WebAction(kind="search", target="Python")],
            web_cfg=test_cfg,
            mode="tool",
            parent=self,
        )
        self._test_web_worker = worker
        worker.finished_report.connect(self._on_test_web_done)
        worker.finished.connect(worker.deleteLater)
        worker.start()

    def _on_test_web_done(self, report: WebReport) -> None:
        self._test_web_worker = None
        self.btn_test_web.setEnabled(True)
        self.btn_test_web.setText("Testuj wyszukiwanie")

        lines = [report.summary]
        for idx, r in enumerate(report.results[:3], start=1):
            lines.append(f"{idx}. {r.title}\n   {r.url}")
        if report.errors:
            lines.append("\nUwagi / błędy:\n" + "\n".join(report.errors[:3]))

        if report.results:
            QMessageBox.information(self, "Test wyszukiwania — OK", "\n".join(lines))
        else:
            QMessageBox.warning(self, "Test wyszukiwania — brak wyników", "\n".join(lines))

    def _clean_temp_media(self) -> None:
        target = Path(self.ed_temp_dir.text().strip() or str(DEFAULT_TEMP_MEDIA_DIR))
        if not target.is_dir():
            QMessageBox.information(self, "Cache mediów", "Folder cache jeszcze nie istnieje.")
            return
        removed = 0
        for p in target.iterdir():
            if p.is_file() and (
                (p.name.startswith("img_") or p.name.startswith("pdf_")) and p.suffix.lower() == ".png"
                or p.name.startswith("_gemma_run_") and p.suffix.lower() == ".py"
            ):
                try:
                    p.unlink()
                    removed += 1
                except Exception:
                    pass
        QMessageBox.information(self, "Cache", f"Usunięto plików tymczasowych: {removed}.")

    def _capture_current_window_metrics(self) -> None:
        if self._get_window_metrics is None:
            return
        win_w, win_h, win_max, side_w, show_side = self._get_window_metrics()
        self.spin_win_w.setValue(max(720, win_w))
        self.spin_win_h.setValue(max(520, win_h))
        self.chk_win_max.setChecked(win_max)
        self.spin_sidebar_w.setValue(max(190, min(460, side_w)))
        self.chk_show_sidebar.setChecked(show_side)

    def _export_json(self) -> None:
        chosen, _ = QFileDialog.getSaveFileName(
            self,
            "Eksportuj konfigurację",
            str(self._settings_path.parent / "gemma_settings_backup.json"),
            "JSON (*.json)",
        )
        if not chosen:
            return
        try:
            cfg, app, fcfg, py_cfg, web_cfg = self.collect_settings()
            SettingsManager(self._settings_path).export_to(
                Path(chosen), cfg, app, fcfg, py_cfg, web_cfg
            )
            QMessageBox.information(self, "Eksport", f"Zapisano kopię ustawień do:\n{chosen}")
        except Exception as exc:
            QMessageBox.warning(self, "Błąd eksportu", str(exc))

    def _import_json(self) -> None:
        chosen, _ = QFileDialog.getOpenFileName(
            self,
            "Importuj konfigurację",
            str(self._settings_path.parent),
            "JSON (*.json)",
        )
        if not chosen:
            return
        try:
            cfg, app, fcfg, py_cfg, web_cfg = SettingsManager.import_from(Path(chosen))
            self.load_settings(cfg, app, fcfg, py_cfg, web_cfg)
            QMessageBox.information(
                self,
                "Import",
                "Wczytano ustawienia z pliku JSON. Kliknij „Zastosuj” lub „Zapisz i wróć do czatu”, aby je aktywować.",
            )
        except Exception as exc:
            QMessageBox.warning(self, "Błąd importu", str(exc))

    def load_settings(
        self,
        cfg: InferenceConfig,
        appearance: AppearanceSettings,
        files_cfg: FilesAndLimitsConfig,
        py_cfg: PythonToolsConfig,
        web_cfg: WebSearchConfig,
    ) -> None:
        self._base_cfg = cfg
        self._base_app = appearance
        self._base_files = files_cfg
        self._base_py = py_cfg
        self._base_web = web_cfg

        self.spin_max_tokens.setValue(cfg.max_tokens)
        self.spin_ctx.setValue(cfg.ctx_size)
        self.spin_ngl.setValue(cfg.ngl)
        self.spin_history.setValue(cfg.history_messages)
        self.chk_no_mmproj_offload.setChecked(cfg.no_mmproj_offload)

        self.chk_sampling.setChecked(cfg.use_sampling_overrides)
        self.spin_temp.setValue(cfg.temperature)
        self.spin_top_p.setValue(cfg.top_p)
        self.spin_top_k.setValue(cfg.top_k)
        self.spin_repeat.setValue(cfg.repeat_penalty)
        self.spin_seed.setValue(cfg.seed)
        self.spin_threads.setValue(cfg.threads)
        self._toggle_sampling_fields(cfg.use_sampling_overrides)
        self.ed_sys_prompt.setPlainText(cfg.system_prompt)

        idx_t = self.combo_theme.findData(appearance.theme_name)
        self.combo_theme.setCurrentIndex(idx_t if idx_t >= 0 else 0)
        idx_a = self.combo_accent.findData(appearance.accent_name)
        self.combo_accent.setCurrentIndex(idx_a if idx_a >= 0 else 0)

        self.font_ui.setCurrentFont(QFont(appearance.ui_font_family))
        self.spin_ui_sz.setValue(appearance.ui_font_size)
        self.spin_chat_sz.setValue(appearance.chat_font_size)
        self.font_code.setCurrentFont(QFont(appearance.code_font_family))
        self.spin_code_sz.setValue(appearance.code_font_size)

        self.spin_width.setValue(appearance.chat_max_width)
        self.spin_radius.setValue(appearance.bubble_radius)
        self.chk_compact.setChecked(appearance.bubble_compact)
        self.chk_highlight.setChecked(appearance.syntax_highlight)
        self.chk_wrap_code.setChecked(appearance.wrap_code_lines)
        self.chk_timestamps.setChecked(appearance.show_timestamps)
        self.chk_autoscroll.setChecked(appearance.auto_scroll)

        self.chk_show_sidebar.setChecked(appearance.show_sidebar)
        self.spin_sidebar_w.setValue(max(190, min(460, appearance.sidebar_width)))
        self.spin_win_w.setValue(max(720, appearance.window_width))
        self.spin_win_h.setValue(max(520, appearance.window_height))
        self.chk_win_max.setChecked(appearance.window_maximized)

        self.spin_img_side.setValue(files_cfg.max_image_side_px)
        self.spin_pdf_render_pages.setValue(files_cfg.pdf_max_render_pages)
        self.spin_pdf_text_pages.setValue(files_cfg.pdf_max_text_pages)
        self.spin_pdf_scan_thresh.setValue(files_cfg.pdf_min_text_chars_for_scan)
        self.spin_max_text_file.setValue(files_cfg.max_text_file_chars)
        self.spin_max_hist_chars.setValue(files_cfg.max_history_chars)
        self.spin_max_total_prompt.setValue(files_cfg.max_total_prompt_chars)
        self.spin_max_file_read.setValue(files_cfg.max_file_read_chars)
        self.spin_chars_per_token.setValue(files_cfg.chars_per_token)
        self.spin_tokens_per_image.setValue(files_cfg.tokens_per_image)
        self.spin_max_html_bytes.setValue(files_cfg.max_html_bytes)
        self.spin_max_raw_bytes.setValue(files_cfg.max_raw_text_bytes)
        self.spin_max_table_rows.setValue(files_cfg.max_table_rows)
        self.spin_max_table_cols.setValue(files_cfg.max_table_cols)
        self.spin_max_archive_entries.setValue(files_cfg.max_archive_entries)
        self.ed_img_exts.setText(", ".join(files_cfg.supported_image_exts))
        self.ed_text_exts.setPlainText(", ".join(files_cfg.supported_text_exts))

        self.chk_py_enabled.setChecked(py_cfg.enabled)
        self.ed_py_exe.setText(str(py_cfg.python_exe))
        self.ed_py_output_dir.setText(str(py_cfg.output_dir))
        self.chk_py_auto_run.setChecked(py_cfg.auto_run)
        self.chk_py_auto_save.setChecked(py_cfg.auto_save_files)
        self.chk_py_auto_feedback.setChecked(py_cfg.auto_feedback)
        self.spin_py_max_steps.setValue(py_cfg.max_auto_steps)
        self.spin_py_timeout.setValue(py_cfg.timeout_sec)
        self.spin_py_max_stdout.setValue(py_cfg.max_stdout_chars)
        self.spin_py_max_files.setValue(py_cfg.max_output_files)
        self.spin_py_max_file_bytes.setValue(py_cfg.max_file_write_bytes)
        self.ed_py_extra_instr.setPlainText(py_cfg.extra_instruction)

        self.chk_web_enabled.setChecked(web_cfg.enabled)
        idx_p = self.combo_web_provider.findData(web_cfg.provider)
        self.combo_web_provider.setCurrentIndex(idx_p if idx_p >= 0 else 0)
        self.ed_web_region.setText(web_cfg.region)
        self.ed_web_searxng.setText(web_cfg.searxng_url)
        self.chk_web_auto_run.setChecked(web_cfg.auto_run)
        self.chk_web_auto_feedback.setChecked(web_cfg.auto_feedback)
        self.chk_web_presearch.setChecked(web_cfg.presearch_enabled)
        self.spin_web_max_steps.setValue(web_cfg.max_auto_steps)
        self.spin_web_max_results.setValue(web_cfg.max_results)
        self.spin_web_fetch_top.setValue(web_cfg.fetch_top_pages)
        self.spin_web_timeout.setValue(web_cfg.timeout_sec)
        self.spin_web_max_fetch_bytes.setValue(web_cfg.max_fetch_bytes)
        self.spin_web_max_page_chars.setValue(web_cfg.max_page_chars)
        self.spin_web_max_total_chars.setValue(web_cfg.max_total_chars)
        self.ed_web_extra_instr.setPlainText(web_cfg.extra_instruction)

        self.ed_cli.setText(str(cfg.cli_path))
        self.ed_model.setText(str(cfg.model_path))
        self.ed_mmproj.setText(str(cfg.mmproj_path))
        self.combo_flag.setCurrentText(cfg.image_arg_flag)
        self.ed_extra_args.setText(cfg.extra_args)
        self.ed_sessions_dir.setText(str(files_cfg.sessions_dir))
        self.ed_temp_dir.setText(str(files_cfg.temp_media_dir))

        self._preview_bubble.apply_appearance(appearance)

    def collect_settings(
        self,
    ) -> tuple[
        InferenceConfig,
        AppearanceSettings,
        FilesAndLimitsConfig,
        PythonToolsConfig,
        WebSearchConfig,
    ]:
        cfg = InferenceConfig(
            cli_path=Path(self.ed_cli.text().strip()),
            model_path=Path(self.ed_model.text().strip()),
            mmproj_path=Path(self.ed_mmproj.text().strip()),
            ngl=self.spin_ngl.value(),
            max_tokens=self.spin_max_tokens.value(),
            ctx_size=self.spin_ctx.value(),
            use_sampling_overrides=self.chk_sampling.isChecked(),
            temperature=self.spin_temp.value(),
            top_p=self.spin_top_p.value(),
            top_k=self.spin_top_k.value(),
            repeat_penalty=self.spin_repeat.value(),
            seed=self.spin_seed.value(),
            threads=self.spin_threads.value(),
            history_messages=self.spin_history.value(),
            no_mmproj_offload=self.chk_no_mmproj_offload.isChecked(),
            image_arg_flag=self.combo_flag.currentText().strip() or "--image",
            extra_args=self.ed_extra_args.text().strip(),
            system_prompt=self.ed_sys_prompt.toPlainText().strip(),
        )
        app = AppearanceSettings(
            theme_name=str(self.combo_theme.currentData()),
            accent_name=str(self.combo_accent.currentData()),
            ui_font_family=self.font_ui.currentFont().family(),
            ui_font_size=self.spin_ui_sz.value(),
            chat_font_size=self.spin_chat_sz.value(),
            code_font_family=self.font_code.currentFont().family(),
            code_font_size=self.spin_code_sz.value(),
            chat_max_width=self.spin_width.value(),
            bubble_radius=self.spin_radius.value(),
            bubble_compact=self.chk_compact.isChecked(),
            show_timestamps=self.chk_timestamps.isChecked(),
            syntax_highlight=self.chk_highlight.isChecked(),
            wrap_code_lines=self.chk_wrap_code.isChecked(),
            auto_scroll=self.chk_autoscroll.isChecked(),
            show_sidebar=self.chk_show_sidebar.isChecked(),
            sidebar_width=self.spin_sidebar_w.value(),
            window_width=self.spin_win_w.value(),
            window_height=self.spin_win_h.value(),
            window_maximized=self.chk_win_max.isChecked(),
        )
        sessions_raw = self.ed_sessions_dir.text().strip()
        temp_raw = self.ed_temp_dir.text().strip()
        files_cfg = FilesAndLimitsConfig(
            sessions_dir=Path(sessions_raw) if sessions_raw else DEFAULT_SESSIONS_DIR,
            temp_media_dir=Path(temp_raw) if temp_raw else DEFAULT_TEMP_MEDIA_DIR,
            supported_image_exts=normalize_exts(self.ed_img_exts.text(), DEFAULT_IMAGE_EXTS),
            supported_text_exts=normalize_exts(self.ed_text_exts.toPlainText(), DEFAULT_TEXT_EXTS),
            max_image_side_px=self.spin_img_side.value(),
            pdf_max_render_pages=self.spin_pdf_render_pages.value(),
            pdf_max_text_pages=self.spin_pdf_text_pages.value(),
            pdf_min_text_chars_for_scan=self.spin_pdf_scan_thresh.value(),
            max_file_read_chars=self.spin_max_file_read.value(),
            max_text_file_chars=self.spin_max_text_file.value(),
            max_history_chars=self.spin_max_hist_chars.value(),
            max_total_prompt_chars=self.spin_max_total_prompt.value(),
            max_raw_text_bytes=self.spin_max_raw_bytes.value(),
            max_html_bytes=self.spin_max_html_bytes.value(),
            max_table_rows=self.spin_max_table_rows.value(),
            max_table_cols=self.spin_max_table_cols.value(),
            max_archive_entries=self.spin_max_archive_entries.value(),
            chars_per_token=self.spin_chars_per_token.value(),
            tokens_per_image=self.spin_tokens_per_image.value(),
        )
        py_exe_raw = self.ed_py_exe.text().strip()
        py_out_raw = self.ed_py_output_dir.text().strip()
        py_cfg = PythonToolsConfig(
            enabled=self.chk_py_enabled.isChecked(),
            python_exe=Path(py_exe_raw) if py_exe_raw else DEFAULT_PYTHON_EXE,
            output_dir=Path(py_out_raw) if py_out_raw else DEFAULT_OUTPUT_DIR,
            timeout_sec=self.spin_py_timeout.value(),
            auto_run=self.chk_py_auto_run.isChecked(),
            auto_save_files=self.chk_py_auto_save.isChecked(),
            auto_feedback=self.chk_py_auto_feedback.isChecked(),
            max_auto_steps=self.spin_py_max_steps.value(),
            max_stdout_chars=self.spin_py_max_stdout.value(),
            max_output_files=self.spin_py_max_files.value(),
            max_file_write_bytes=self.spin_py_max_file_bytes.value(),
            extra_instruction=self.ed_py_extra_instr.toPlainText().strip(),
        )
        web_cfg = self._collect_web_cfg()
        return cfg, app, files_cfg, py_cfg, web_cfg

    def update_preview(self, appearance: AppearanceSettings) -> None:
        self._preview_bubble.apply_appearance(appearance)

    def _emit_apply(self, return_to_chat: bool) -> None:
        cfg, app, fcfg, py_cfg, web_cfg = self.collect_settings()
        if cfg.extra_args:
            try:
                shlex.split(cfg.extra_args)
            except ValueError as exc:
                QMessageBox.warning(self, "Błąd flag CLI", f"Niepoprawne dodatkowe flagi CLI:\n{exc}")
                return
        self._base_cfg = cfg
        self._base_app = app
        self._base_files = fcfg
        self._base_py = py_cfg
        self._base_web = web_cfg
        self.ed_img_exts.setText(", ".join(fcfg.supported_image_exts))
        self.ed_text_exts.setPlainText(", ".join(fcfg.supported_text_exts))
        self.settings_applied.emit(cfg, app, fcfg, py_cfg, web_cfg, return_to_chat)

    def _restore_defaults(self) -> None:
        ans = QMessageBox.question(
            self,
            "Przywróć domyślne",
            "Czy na pewno przywrócić domyślne wartości we wszystkich zakładkach ustawień?",
            QMessageBox.Yes | QMessageBox.No,
            QMessageBox.No,
        )
        if ans != QMessageBox.Yes:
            return
        self.load_settings(
            InferenceConfig(),
            AppearanceSettings(),
            FilesAndLimitsConfig(),
            PythonToolsConfig(),
            WebSearchConfig(),
        )