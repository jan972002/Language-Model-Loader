from .config import AppearanceSettings

THEME_LABELS = {
    "gemini_dark": "Gemini Dark",
    "midnight": "Midnight Blue",
    "oled": "OLED Black",
    "light": "Jasny (Light)",
}

ACCENT_LABELS = {
    "blue": "Niebieski",
    "purple": "Fioletowy",
    "emerald": "Szmaragdowy",
    "amber": "Bursztynowy",
    "rose": "Różowy",
}

THEMES: dict[str, dict] = {
    "gemini_dark": {
        "is_dark": True,
        "bg_app": "#131314",
        "bg_sidebar": "#1b1c1f",
        "bg_surface": "#1e1f24",
        "bg_surface_alt": "#26282f",
        "bg_user_bubble": "#20334d",
        "border_user_bubble": "#345582",
        "bg_assistant_bubble": "#1b1d22",
        "border_assistant_bubble": "#2e323b",
        "bg_code": "#0f1116",
        "bg_code_header": "#20232b",
        "border_code": "#313642",
        "bg_inline_code": "#282c36",
        "fg_inline_code": "#f0c674",
        "bg_input": "#1e1f24",
        "bg_log": "#0a0b0e",
        "fg_log": "#93c5fd",
        "fg_primary": "#eef2f6",
        "fg_secondary": "#cbd5e1",
        "fg_muted": "#9aa0a6",
        "border": "#2c2f36",
        "border_strong": "#3c414d",
        "hover": "#2c303a",
        "scroll_handle": "#3a3f4a",
        "scroll_hover": "#515868",
        "code_kw": "#c792ea",
        "code_builtin": "#82aaff",
        "code_str": "#a3e635",
        "code_cmt": "#6b7280",
        "code_num": "#f78c6c",
        "code_func": "#7dd3fc",
        "code_key": "#93c5fd",
    },
    "midnight": {
        "is_dark": True,
        "bg_app": "#0b1120",
        "bg_sidebar": "#0f172a",
        "bg_surface": "#152036",
        "bg_surface_alt": "#1e293b",
        "bg_user_bubble": "#1e3a5f",
        "border_user_bubble": "#3b6ea5",
        "bg_assistant_bubble": "#111b2e",
        "border_assistant_bubble": "#26354d",
        "bg_code": "#080d19",
        "bg_code_header": "#192640",
        "border_code": "#2b3e5e",
        "bg_inline_code": "#1f2e4a",
        "fg_inline_code": "#fde68a",
        "bg_input": "#131e33",
        "bg_log": "#060a14",
        "fg_log": "#93c5fd",
        "fg_primary": "#f1f5f9",
        "fg_secondary": "#cbd5e1",
        "fg_muted": "#94a3b8",
        "border": "#22304a",
        "border_strong": "#33476b",
        "hover": "#22324d",
        "scroll_handle": "#334155",
        "scroll_hover": "#475569",
        "code_kw": "#d8b4fe",
        "code_builtin": "#60a5fa",
        "code_str": "#86efac",
        "code_cmt": "#64748b",
        "code_num": "#fdba74",
        "code_func": "#67e8f9",
        "code_key": "#93c5fd",
    },
    "oled": {
        "is_dark": True,
        "bg_app": "#000000",
        "bg_sidebar": "#09090b",
        "bg_surface": "#111114",
        "bg_surface_alt": "#18181c",
        "bg_user_bubble": "#142438",
        "border_user_bubble": "#2c4c74",
        "bg_assistant_bubble": "#0c0c0f",
        "border_assistant_bubble": "#27272a",
        "bg_code": "#050507",
        "bg_code_header": "#141418",
        "border_code": "#27272a",
        "bg_inline_code": "#1c1c21",
        "fg_inline_code": "#fcd34d",
        "bg_input": "#0f0f12",
        "bg_log": "#030304",
        "fg_log": "#a1a1aa",
        "fg_primary": "#f4f4f5",
        "fg_secondary": "#d4d4d8",
        "fg_muted": "#a1a1aa",
        "border": "#222226",
        "border_strong": "#34343b",
        "hover": "#1f1f24",
        "scroll_handle": "#33333a",
        "scroll_hover": "#4a4a54",
        "code_kw": "#c084fc",
        "code_builtin": "#60a5fa",
        "code_str": "#4ade80",
        "code_cmt": "#71717a",
        "code_num": "#fb923c",
        "code_func": "#38bdf8",
        "code_key": "#93c5fd",
    },
    "light": {
        "is_dark": False,
        "bg_app": "#f5f7fb",
        "bg_sidebar": "#ebeff5",
        "bg_surface": "#ffffff",
        "bg_surface_alt": "#eef2f8",
        "bg_user_bubble": "#dce9fb",
        "border_user_bubble": "#adc8ee",
        "bg_assistant_bubble": "#ffffff",
        "border_assistant_bubble": "#d7deea",
        "bg_code": "#f8fafc",
        "bg_code_header": "#e7ecf4",
        "border_code": "#cbd5e1",
        "bg_inline_code": "#e6ecf5",
        "fg_inline_code": "#9a3412",
        "bg_input": "#ffffff",
        "bg_log": "#f1f5f9",
        "fg_log": "#1e3a8a",
        "fg_primary": "#18212f",
        "fg_secondary": "#334155",
        "fg_muted": "#64748b",
        "border": "#d5dce6",
        "border_strong": "#b8c4d6",
        "hover": "#dde4ef",
        "scroll_handle": "#bcc7d8",
        "scroll_hover": "#9aa8be",
        "code_kw": "#7c3aed",
        "code_builtin": "#1d4ed8",
        "code_str": "#15803d",
        "code_cmt": "#64748b",
        "code_num": "#c2410c",
        "code_func": "#0369a1",
        "code_key": "#1e40af",
    },
}

ACCENTS: dict[str, dict] = {
    "blue": {
        "accent": "#3b82f6",
        "accent_hover": "#4f8ff7",
        "accent_soft": "#1e3a5f",
        "accent_soft_light": "#dbeafe",
        "accent_border": "#60a5fa",
        "accent_text": "#93c5fd",
        "accent_text_light": "#1d4ed8",
    },
    "purple": {
        "accent": "#8b5cf6",
        "accent_hover": "#9d75f8",
        "accent_soft": "#2e1f54",
        "accent_soft_light": "#ede9fe",
        "accent_border": "#a78bfa",
        "accent_text": "#c4b5fd",
        "accent_text_light": "#6d28d9",
    },
    "emerald": {
        "accent": "#10b981",
        "accent_hover": "#22c993",
        "accent_soft": "#123b30",
        "accent_soft_light": "#d1fae5",
        "accent_border": "#34d399",
        "accent_text": "#6ee7b7",
        "accent_text_light": "#047857",
    },
    "amber": {
        "accent": "#d97706",
        "accent_hover": "#ea8b17",
        "accent_soft": "#422a0f",
        "accent_soft_light": "#fef3c7",
        "accent_border": "#f59e0b",
        "accent_text": "#fcd34d",
        "accent_text_light": "#b45309",
    },
    "rose": {
        "accent": "#e11d48",
        "accent_hover": "#f43f5e",
        "accent_soft": "#451727",
        "accent_soft_light": "#ffe4e6",
        "accent_border": "#fb7185",
        "accent_text": "#fda4af",
        "accent_text_light": "#be123c",
    },
}


def get_palette(appearance: AppearanceSettings) -> dict:
    base = dict(THEMES.get(appearance.theme_name, THEMES["gemini_dark"]))
    acc = ACCENTS.get(appearance.accent_name, ACCENTS["blue"])
    base["accent"] = acc["accent"]
    base["accent_hover"] = acc["accent_hover"]
    base["accent_soft"] = acc["accent_soft"] if base["is_dark"] else acc["accent_soft_light"]
    base["accent_border"] = acc["accent_border"]
    base["accent_text"] = acc["accent_text"] if base["is_dark"] else acc["accent_text_light"]
    base["ui_font_family"] = appearance.ui_font_family
    base["ui_font_size"] = appearance.ui_font_size
    base["chat_font_size"] = appearance.chat_font_size
    base["code_font_family"] = appearance.code_font_family
    base["code_font_size"] = appearance.code_font_size
    return base


def build_qss(appearance: AppearanceSettings) -> str:
    p = get_palette(appearance)
    ui_sz = appearance.ui_font_size
    chat_sz = appearance.chat_font_size
    code_sz = appearance.code_font_size
    rad = appearance.bubble_radius
    btn_pad_v = 5 if appearance.bubble_compact else 7
    btn_pad_h = 11 if appearance.bubble_compact else 13
    ui_font = appearance.ui_font_family.replace('"', "")
    code_font = appearance.code_font_family.replace('"', "")

    return f"""
QMainWindow, QDialog, QMessageBox {{
    background-color: {p['bg_app']};
    color: {p['fg_primary']};
    font-family: "{ui_font}", "Segoe UI", Arial, sans-serif;
    font-size: {ui_sz}px;
}}
QMainWindow[qss_rounded="true"] {{
    background-color: transparent;
}}

QLabel, QCheckBox {{
    background-color: transparent;
    color: {p['fg_primary']};
    border: none;
    font-family: "{ui_font}", "Segoe UI", Arial, sans-serif;
    font-size: {ui_sz}px;
    font-weight: 400;
}}

QLabel {{
    padding: 0px 2px;
}}

QToolTip {{
    background-color: {p['bg_surface_alt']};
    color: {p['fg_primary']};
    border: 1px solid {p['border_strong']};
    padding: 4px 8px;
}}

QLabel#AppBrand {{
    color: {p['accent_text']};
    font-size: {ui_sz + 2}px;
    font-weight: 700;
    padding: 2px 4px 6px 4px;
}}

QLabel#HeaderTitle {{
    color: {p['fg_primary']};
    font-size: {ui_sz + 2}px;
    font-weight: 600;
}}

QLabel#ModelBadge {{
    background-color: {p['bg_surface']};
    color: {p['accent_text']};
    border: 1px solid {p['border_strong']};
    border-radius: 10px;
    padding: 4px 10px;
    font-size: {max(10, ui_sz - 2)}px;
    font-weight: 600;
}}

QComboBox#ModelSelector {{
    background-color: {p['bg_surface']};
    color: {p['accent_text']};
    border: 1px solid {p['border_strong']};
    border-radius: 10px;
    padding: 4px 10px;
    font-size: {max(10, ui_sz - 2)}px;
    font-weight: 600;
}}
QComboBox#ModelSelector:hover,
QComboBox#ModelSelector:focus {{
    background-color: {p['hover']};
    border-color: {p['accent_border']};
}}
QComboBox#ModelSelector QAbstractItemView {{
    background-color: {p['bg_surface']};
    color: {p['fg_primary']};
    border: 1px solid {p['border_strong']};
    selection-background-color: {p['accent_soft']};
    selection-color: {p['fg_primary']};
    outline: none;
    padding: 4px;
}}

QLabel#RoleHeader {{
    color: {p['fg_muted']};
    font-size: {max(10, ui_sz - 2)}px;
    font-weight: 600;
}}

QLabel#MessageBody {{
    color: {p['fg_primary']};
    font-size: {chat_sz}px;
}}

QLabel#EmptyHint {{
    color: {p['fg_muted']};
    font-size: {chat_sz + 4}px;
    font-weight: 500;
}}

QLabel#StatusLabel {{
    color: {p['fg_muted']};
    font-size: {max(10, ui_sz - 1)}px;
}}

QLabel#SectionHint {{
    color: {p['fg_muted']};
    font-size: {max(10, ui_sz - 1)}px;
}}

QLabel#ChipLabel {{
    color: {p['fg_primary']};
    font-size: {max(10, ui_sz - 1)}px;
}}

QLabel#FileBadge {{
    color: {p['accent_text']};
    font-size: {max(10, ui_sz - 1)}px;
    padding: 2px 0;
}}

QLabel#CodeLangLabel {{
    color: {p['accent_text']};
    font-size: {max(10, ui_sz - 2)}px;
    font-weight: 700;
}}

QLabel#CodeMetaLabel {{
    color: {p['fg_muted']};
    font-size: {max(9, ui_sz - 2)}px;
}}

QFrame#WindowRoot {{
    background-color: {p['bg_app']};
    border: 1px solid {p['border_strong']};
}}
QFrame#WindowRoot[maximized="true"],
QFrame#WindowRoot[dwm_rounded="true"] {{
    border: none;
}}

QFrame#WindowRoot[qss_rounded="true"] {{
    border-radius: 12px;
}}
QFrame#WindowRoot[qss_rounded="true"] QFrame#CustomTitleBar {{
    border-top-left-radius: 11px;
    border-top-right-radius: 11px;
}}
QFrame#WindowRoot[qss_rounded="true"] QPushButton#WinCloseBtn {{
    border-top-right-radius: 11px;
}}
QFrame#WindowRoot[qss_rounded="true"] QFrame#Sidebar {{
    border-bottom-left-radius: 11px;
}}
QFrame#WindowRoot[qss_rounded="true"] QFrame#ChatArea,
QFrame#WindowRoot[qss_rounded="true"] QFrame#LogPage,
QFrame#WindowRoot[qss_rounded="true"] QFrame#SettingsPage {{
    border-bottom-left-radius: 11px;
    border-bottom-right-radius: 11px;
}}
QFrame#WindowRoot[qss_rounded="true"] QFrame#SettingsFooter {{
    border-bottom-right-radius: 11px;
}}

QFrame#Sidebar {{
    background-color: {p['bg_sidebar']};
    border: none;
    border-right: 1px solid {p['border']};
}}

QFrame#TopBar {{
    background-color: {p['bg_app']};
    border: none;
    border-bottom: 1px solid {p['border']};
}}

QFrame#NavTabStrip {{
    background-color: {p['bg_surface']};
    border: 1px solid {p['border']};
    border-radius: 11px;
}}

QFrame#ChatArea, QFrame#LogPage, QFrame#SettingsPage {{
    background-color: {p['bg_app']};
    border: none;
}}

QFrame#ToolPanel {{
    background-color: {p['bg_surface']};
    border: 1px solid {p['border_strong']};
    border-radius: 12px;
}}

QFrame#SettingsFooter {{
    background-color: {p['bg_sidebar']};
    border: none;
    border-top: 1px solid {p['border']};
}}

QListWidget#ConvList {{
    background-color: transparent;
    border: none;
    outline: none;
    color: {p['fg_secondary']};
    font-size: {ui_sz}px;
}}
QListWidget#ConvList::item,
QListWidget#ConvList::item:hover,
QListWidget#ConvList::item:selected {{
    background: transparent;
    border: none;
    padding: 0px;
    margin: 0px;
}}
QScrollArea#ChipScroll QScrollBar:horizontal {{
    height: 6px;
    margin: 0px 2px 0px 2px;
}}
QScrollArea#ChipScroll QScrollBar::handle:horizontal {{
    border-radius: 3px;
}}

QAbstractScrollArea::corner {{
    background: transparent;
    border: none;
}}
QScrollArea#ChatScroll, QScrollArea#SettingsScroll {{
    background-color: {p['bg_app']};
    border: none;
}}
QWidget#ChatContainer, QWidget#SettingsScrollBody {{
    background-color: {p['bg_app']};
}}

QFrame#UserBubble {{
    background-color: {p['bg_user_bubble']};
    border: 1px solid {p['border_user_bubble']};
    border-radius: {rad}px;
}}
QFrame#AssistantBubble {{
    background-color: {p['bg_assistant_bubble']};
    border: 1px solid {p['border_assistant_bubble']};
    border-radius: {rad}px;
}}

QFrame#CodeCard {{
    background-color: {p['bg_code']};
    border: 1px solid {p['border_code']};
    border-radius: 12px;
}}
QFrame#CodeHeader {{
    background-color: {p['bg_code_header']};
    border: none;
    border-bottom: 1px solid {p['border_code']};
    border-top-left-radius: 11px;
    border-top-right-radius: 11px;
}}
QPlainTextEdit#CodeEditor {{
    background-color: {p['bg_code']};
    color: {p['fg_primary']};
    border: none;
    border-bottom-left-radius: 11px;
    border-bottom-right-radius: 11px;
    font-family: "{code_font}", "Consolas", monospace;
    font-size: {code_sz}px;
    selection-background-color: {p['accent']};
    selection-color: #ffffff;
}}
QPlainTextEdit#TextCardEditor {{
    background-color: {p['bg_code']};
    color: {p['fg_primary']};
    border: none;
    border-bottom-left-radius: 11px;
    border-bottom-right-radius: 11px;
    font-family: "{ui_font}", "Segoe UI", Arial, sans-serif;
    font-size: {chat_sz}px;
    selection-background-color: {p['accent']};
    selection-color: #ffffff;
}}

QLabel#ThumbLabel {{
    background-color: {p['bg_code']};
    border: 1px solid {p['border_strong']};
    border-radius: 8px;
    padding: 2px;
}}

QFrame#ComposerBox {{
    background-color: {p['bg_input']};
    border: 1px solid {p['border_strong']};
    border-radius: {min(22, rad + 2)}px;
}}
QTextEdit#PromptInput {{
    background-color: transparent;
    color: {p['fg_primary']};
    border: none;
    font-family: "{ui_font}", "Segoe UI", Arial, sans-serif;
    font-size: {chat_sz}px;
    selection-background-color: {p['accent']};
    selection-color: #ffffff;
}}

QScrollArea#ChipScroll {{
    background-color: transparent;
    border: none;
}}
QWidget#ChipContainer {{
    background-color: transparent;
}}
QFrame#AttachmentChip {{
    background-color: {p['bg_surface_alt']};
    border: 1px solid {p['border_strong']};
    border-radius: 10px;
}}

QPushButton {{
    background-color: {p['bg_surface_alt']};
    color: {p['fg_primary']};
    border: 1px solid {p['border_strong']};
    border-radius: 10px;
    padding: {btn_pad_v}px {btn_pad_h}px;
    font-weight: 500;
    font-size: {ui_sz}px;
}}
QPushButton:hover {{
    background-color: {p['hover']};
    border-color: {p['accent_border']};
}}
QPushButton:pressed {{
    background-color: {p['bg_surface']};
}}
QPushButton:disabled {{
    background-color: {p['bg_surface']};
    color: {p['fg_muted']};
    border-color: {p['border']};
}}

QPushButton#NavTabBtn {{
    background-color: transparent;
    color: {p['fg_muted']};
    border: none;
    border-radius: 9px;
    padding: 5px 14px;
    font-weight: 600;
    font-size: {max(11, ui_sz)}px;
}}
QPushButton#NavTabBtn:hover {{
    color: {p['fg_primary']};
    background-color: {p['hover']};
}}
QPushButton#NavTabBtn:checked {{
    background-color: {p['accent_soft']};
    color: {p['accent_text']};
    border: 1px solid {p['accent_border']};
}}

QPushButton#NewChatBtn {{
    background-color: {p['accent_soft']};
    border: 1px solid {p['accent_border']};
    color: {p['fg_primary']};
    font-weight: 600;
    padding: 9px 14px;
    text-align: left;
}}
QPushButton#NewChatBtn:hover {{
    border-color: {p['accent']};
    background-color: {p['hover']};
}}

QPushButton#PrimaryBtn {{
    background-color: {p['accent']};
    border: 1px solid {p['accent_border']};
    color: #ffffff;
    font-weight: 600;
    padding: {btn_pad_v}px {btn_pad_h + 4}px;
}}
QPushButton#PrimaryBtn:hover {{
    background-color: {p['accent_hover']};
}}

QPushButton#StopBtn {{
    background-color: #b91c1c;
    border: 1px solid #ef4444;
    color: #ffffff;
    font-weight: 600;
    padding: {btn_pad_v}px {btn_pad_h + 4}px;
}}
QPushButton#StopBtn:hover {{
    background-color: #dc2626;
}}

QPushButton#GhostBtn {{
    background-color: transparent;
    border: 1px solid {p['border']};
    color: {p['fg_secondary']};
    padding: 4px 10px;
    border-radius: 8px;
}}
QPushButton#GhostBtn:hover {{
    background-color: {p['hover']};
    color: {p['fg_primary']};
    border-color: {p['border_strong']};
}}

QPushButton#FileChipBtn {{
    background-color: {p['bg_surface_alt']};
    border: 1px solid {p['border']};
    color: {p['fg_secondary']};
    padding: 2px 8px;
    border-radius: 7px;
    font-size: {max(10, ui_sz - 1)}px;
}}
QPushButton#FileChipBtn:hover {{
    background-color: {p['hover']};
    color: {p['fg_primary']};
    border-color: {p['accent_border']};
}}

QPushButton#CopyBtn {{
    background-color: {p['bg_surface']};
    border: 1px solid {p['border_strong']};
    color: {p['fg_secondary']};
    padding: 3px 10px;
    border-radius: 7px;
    font-size: {max(10, ui_sz - 2)}px;
    font-weight: 600;
}}
QPushButton#CopyBtn:hover {{
    background-color: {p['accent_soft']};
    color: {p['fg_primary']};
    border-color: {p['accent_border']};
}}

QPushButton#BubbleCopyBtn {{
    background-color: transparent;
    border: 1px solid transparent;
    color: {p['fg_muted']};
    padding: 2px 8px;
    border-radius: 6px;
    font-size: {max(10, ui_sz - 2)}px;
}}
QPushButton#BubbleCopyBtn:hover {{
    background-color: {p['hover']};
    border-color: {p['border']};
    color: {p['fg_primary']};
}}

QPushButton#DangerBtn:hover {{
    background-color: #7f1d1d;
    border-color: #ef4444;
    color: #ffffff;
}}

QPushButton#ChipRemoveBtn {{
    background-color: transparent;
    border: none;
    color: {p['fg_muted']};
    padding: 0px 4px;
    font-weight: 700;
    min-width: 16px;
    max-width: 18px;
}}
QPushButton#ChipRemoveBtn:hover {{
    color: #ef4444;
}}

QPlainTextEdit#LogBox {{
    background-color: {p['bg_log']};
    color: {p['fg_log']};
    border: 1px solid {p['border']};
    border-radius: 10px;
    font-family: "{code_font}", "Consolas", monospace;
    font-size: {max(10, code_sz - 1)}px;
    padding: 8px;
}}

QTabWidget#SettingsTabs::pane {{
    border: 1px solid {p['border']};
    border-radius: 12px;
    background-color: {p['bg_app']};
    top: -1px;
}}

QTabBar::tab {{
    background-color: {p['bg_surface']};
    color: {p['fg_muted']};
    border: 1px solid {p['border']};
    border-bottom: none;
    border-top-left-radius: 9px;
    border-top-right-radius: 9px;
    padding: 7px 16px;
    margin-right: 4px;
    min-height: {max(22, ui_sz + 8)}px;
}}

QTabBar::tab:hover {{
    background-color: {p['hover']};
    color: {p['fg_primary']};
}}

QTabBar::tab:selected {{
    background-color: {p['bg_app']};
    color: {p['accent_text']};
    border-color: {p['border_strong']};
}}

QGroupBox {{
    background-color: {p['bg_surface']};
    border: 1px solid {p['border']};
    border-radius: 12px;
    margin-top: {max(18, ui_sz + 8)}px;
    padding: {max(18, ui_sz + 8)}px 14px 12px 14px;
    color: {p['accent_text']};
}}

QGroupBox::title {{
    subcontrol-origin: margin;
    subcontrol-position: top left;
    left: 12px;
    padding: 2px 12px;
    background-color: {p['bg_app']};
    border-radius: 4px;
}}

QLineEdit, QSpinBox, QDoubleSpinBox, QComboBox, QFontComboBox, QPlainTextEdit#SysPromptEdit {{
    background-color: {p['bg_input']};
    color: {p['fg_primary']};
    border: 1px solid {p['border_strong']};
    border-radius: 8px;
    padding: 6px 10px;
    min-height: {max(22, ui_sz + 6)}px;
    selection-background-color: {p['accent']};
    selection-color: #ffffff;
}}
QLineEdit:focus, QSpinBox:focus, QDoubleSpinBox:focus, QComboBox:focus, QFontComboBox:focus, QPlainTextEdit#SysPromptEdit:focus {{
    border: 1px solid {p['accent_border']};
}}
QComboBox QAbstractItemView, QFontComboBox QAbstractItemView {{
    background-color: {p['bg_surface']};
    color: {p['fg_primary']};
    border: 1px solid {p['border_strong']};
    selection-background-color: {p['accent_soft']};
    selection-color: {p['fg_primary']};
}}

QCheckBox::indicator {{
    width: 17px;
    height: 17px;
    border-radius: 5px;
    border: 1px solid {p['border_strong']};
    background-color: {p['bg_input']};
}}
QCheckBox::indicator:checked {{
    background-color: {p['accent']};
    border-color: {p['accent_border']};
}}

QSlider::groove:horizontal {{
    border: none;
    height: 5px;
    background: {p['border_strong']};
    border-radius: 2px;
}}
QSlider::sub-page:horizontal {{
    background: {p['accent']};
    border-radius: 2px;
}}
QSlider::handle:horizontal {{
    background: {p['fg_primary']};
    border: 2px solid {p['accent']};
    width: 14px;
    height: 14px;
    margin: -6px 0;
    border-radius: 8px;
}}

QSplitter::handle {{
    background-color: {p['border']};
}}
QSplitter::handle:horizontal {{
    width: 3px;
}}
QSplitter::handle:vertical {{
    height: 3px;
}}
QSplitter::handle:hover {{
    background-color: {p['accent']};
}}

QScrollBar:vertical {{
    background: transparent;
    width: 10px;
    margin: 4px 2px 4px 0px;
    border: none;
}}
QScrollBar::handle:vertical {{
    background-color: {p['border_strong']};
    min-height: 36px;
    border-radius: 4px;
}}
QScrollBar::handle:vertical:hover {{
    background-color: {p['scroll_hover']};
}}
QScrollBar::handle:vertical:pressed {{
    background-color: {p['accent']};
}}
QScrollBar::add-line:vertical,
QScrollBar::sub-line:vertical {{
    height: 0px;
    width: 0px;
    background: none;
    border: none;
}}
QScrollBar::add-page:vertical,
QScrollBar::sub-page:vertical {{
    background: transparent;
}}

QScrollBar:horizontal {{
    background: transparent;
    height: 8px;
    margin: 0px 4px 2px 4px;
    border: none;
}}
QScrollBar::handle:horizontal {{
    background-color: {p['border_strong']};
    min-width: 36px;
    border-radius: 3px;
}}
QScrollBar::handle:horizontal:hover {{
    background-color: {p['scroll_hover']};
}}
QScrollBar::handle:horizontal:pressed {{
    background-color: {p['accent']};
}}
QScrollBar::add-line:horizontal,
QScrollBar::sub-line:horizontal {{
    width: 0px;
    height: 0px;
    background: none;
    border: none;
}}
QScrollBar::add-page:horizontal,
QScrollBar::sub-page:horizontal {{
    background: transparent;
}}

QFrame#CustomTitleBar {{
    background-color: {p['bg_sidebar']};
    border: none;
    border-bottom: 1px solid {p['border']};
}}

QLabel#TitleBarText {{
    color: {p['fg_muted']};
    font-size: {max(10, ui_sz - 2)}px;
    font-weight: 600;
}}

QPushButton#WinCtrlBtn, QPushButton#WinCloseBtn {{
    background-color: transparent;
    border: none;
    border-radius: 0px;
    padding: 0px;
}}
QPushButton#WinCtrlBtn:hover {{
    background-color: {p['hover']};
}}
QPushButton#WinCtrlBtn:pressed {{
    background-color: {p['scroll_handle']};
}}
QPushButton#WinCloseBtn:hover {{
    background-color: #e81123;
}}
QPushButton#WinCloseBtn:pressed {{
    background-color: #c50f1f;
}}
QSlider::groove:horizontal {{
    height: 6px;
    background-color: {p['border_strong']};
    border-radius: 3px;
}}
QSlider::sub-page:horizontal {{
    background-color: {p['accent']};
    border-radius: 3px;
}}
QSlider::handle:horizontal {{
    background-color: {p['fg_primary']};
    border: 2px solid {p['accent']};
    width: 14px;
    height: 14px;
    margin: -6px 0;
    border-radius: 9px;
}}
QSlider::handle:horizontal:hover {{
    background-color: {p['accent']};
    border-color: {p['fg_primary']};
}}
"""