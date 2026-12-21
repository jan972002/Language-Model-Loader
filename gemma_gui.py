import sys

from PyQt5.QtCore import Qt
from PyQt5.QtWidgets import QApplication

from gemma_app.config import SettingsManager
from gemma_app.main_window import MainWindow
from gemma_app.theme import build_qss

import faulthandler, sys
faulthandler.enable(file=sys.__stderr__, all_threads=True)

def main() -> int:
    QApplication.setAttribute(Qt.AA_EnableHighDpiScaling, True)
    QApplication.setAttribute(Qt.AA_UseHighDpiPixmaps, True)
    try:
        QApplication.setHighDpiScaleFactorRoundingPolicy(
            Qt.HighDpiScaleFactorRoundingPolicy.PassThrough
        )
    except AttributeError:
        pass

    app = QApplication(sys.argv)
    settings_mgr = SettingsManager()
    cfg, appearance, files_cfg, py_cfg, web_cfg = settings_mgr.load()
    app.setStyleSheet(build_qss(appearance))

    window = MainWindow(settings_mgr, cfg, appearance, files_cfg, py_cfg, web_cfg)
    window.show()
    return app.exec_()


if __name__ == "__main__":
    raise SystemExit(main())