import ctypes
import faulthandler
import sys
from pathlib import Path

if sys.__stderr__ is not None and hasattr(sys.__stderr__, "fileno"):
    try:
        faulthandler.enable(file=sys.__stderr__, all_threads=True)
    except Exception:
        pass

from PyQt5.QtCore import Qt
from PyQt5.QtGui import QFont, QIcon
from PyQt5.QtWidgets import QApplication

from modules.config import SettingsManager
from modules.main_window import MainWindow
from modules.theme import build_qss

APP_USER_MODEL_ID = "local.llm.desktop.launcher.1"
ICON_REL_PATH = "assets/app_icon.ico"


def _setup_windows_app_id() -> None:
    if sys.platform == "win32":
        try:
            ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID(APP_USER_MODEL_ID)
        except Exception:
            pass


def get_resource_path(relative_path: str) -> Path:
    if getattr(sys, "frozen", False):
        meipass = getattr(sys, "_MEIPASS", None)
        if meipass:
            candidate = Path(meipass) / relative_path
            if candidate.exists():
                return candidate
        return Path(sys.executable).resolve().parent / relative_path
    return Path(__file__).resolve().parent / relative_path


def main() -> int:
    _setup_windows_app_id()

    QApplication.setAttribute(Qt.AA_EnableHighDpiScaling, True)
    QApplication.setAttribute(Qt.AA_UseHighDpiPixmaps, True)
    try:
        QApplication.setHighDpiScaleFactorRoundingPolicy(
            Qt.HighDpiScaleFactorRoundingPolicy.PassThrough
        )
    except AttributeError:
        pass

    app = QApplication(sys.argv)
    app.setApplicationName("Language Model Launcher")

    icon_path = get_resource_path(ICON_REL_PATH)
    if icon_path.is_file():
        app.setWindowIcon(QIcon(str(icon_path)))

    settings_mgr = SettingsManager()
    cfg, appearance, files_cfg, py_cfg, web_cfg = settings_mgr.load()

    base_font = QFont(appearance.ui_font_family)
    base_font.setPixelSize(max(10, int(appearance.ui_font_size)))
    app.setFont(base_font)

    app.setStyleSheet(build_qss(appearance))

    window = MainWindow(settings_mgr, cfg, appearance, files_cfg, py_cfg, web_cfg)
    window.show()
    return app.exec_()


if __name__ == "__main__":
    raise SystemExit(main())