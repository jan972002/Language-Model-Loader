#!/usr/bin/env python3
from __future__ import annotations

import os
import shutil
import subprocess
import sys
from pathlib import Path

APP_NAME = "Language Model Launcher"
EXE_FILENAME = f"{APP_NAME}.exe"
FILE_DESCRIPTION = "Language Model Launcher"
COMPANY_NAME = "N&P Technology"
VERSION = "1.0.1.0"

ENTRYPOINT = "Launcher.py"
MODULES_DIR = "modules"
ASSETS_DIR = "assets"
ICON_PATH = "assets/app_icon.ico"

BUILD_PYD_DIR = Path("build_pyd") / MODULES_DIR
BUILD_EXE_DIR = Path("build")
DIST_DIR = BUILD_EXE_DIR / f"{Path(ENTRYPOINT).stem}.dist"

DISABLE_CONSOLE = True
AUTO_LAUNCH = False
SKIP_PYD_BUILD = True
MAX_C_JOBS = 2


EXTRA_INCLUDE_MODULES: list[str] = [
    "ctypes.wintypes",
    "urllib.error",
    "urllib.parse",
    "urllib.request",
    "uuid",
    "sqlite3",
]

EXTRA_INCLUDE_PACKAGES: list[str] = [
    "bs4",
    "docx",
    "extract_msg",
    "lxml",
    "openpyxl",
    "PIL",
    "pptx",
    "psutil",
    "striprtf",
    "tabulate",
    "xlrd",
    "xlsxwriter",
    "yaml",
]

NOFOLLOW_IMPORTS: list[str] = [
    MODULES_DIR,
    "pymupdf",
    "fitz",
    "tkinter",
    "doctest",
    "unittest",
]
# ========================


def run_cmd(cmd: list[str], cwd: Path) -> None:
    print(f">>> {' '.join(cmd)}")
    env = os.environ.copy()
    subprocess.run(cmd, cwd=cwd, env=env, check=True)


def check_nuitka() -> None:
    try:
        subprocess.run(
            [sys.executable, "-m", "nuitka", "--version"],
            check=True,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
    except (subprocess.CalledProcessError, FileNotFoundError):
        print("[BŁĄD] Nie znaleziono Nuitki dla tego interpretera Pythona.")
        print(f"    {sys.executable} -m pip install nuitka")
        sys.exit(1)


def compile_modules_to_pyd(root: Path) -> None:
    src_modules = root / MODULES_DIR
    if not src_modules.is_dir():
        print(f"[BŁĄD] Nie znaleziono folderu: {src_modules}")
        sys.exit(1)

    out_dir = root / BUILD_PYD_DIR
    if out_dir.exists():
        shutil.rmtree(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)

    py_files = sorted(p for p in src_modules.glob("*.py") if p.name != "__init__.py")
    if not py_files:
        print(f"[BŁĄD] Brak plików .py do skompilowania w: {src_modules}")
        sys.exit(1)

    print(f"=== Krok 1/3: Kompilacja {len(py_files)} modułów do .pyd ===")
    for py_file in py_files:
        rel_path = py_file.relative_to(root)
        cmd = [
            sys.executable,
            "-m",
            "nuitka",
            "--module",
            str(rel_path),
            f"--output-dir={BUILD_PYD_DIR}",
            "--remove-output",
        ]
        run_cmd(cmd, cwd=root)

    src_init = src_modules / "__init__.py"
    dst_init = out_dir / "__init__.py"
    if src_init.is_file():
        shutil.copy2(src_init, dst_init)
    else:
        dst_init.touch()


def compile_launcher_to_exe(root: Path) -> None:
    entry = root / ENTRYPOINT
    if not entry.is_file():
        print(f"[BŁĄD] Nie znaleziono pliku startowego: {entry}")
        sys.exit(1)

    print("=== Krok 2/3: Kompilacja Launchera do .exe ===")
    cmd = [
        sys.executable,
        "-m",
        "nuitka",
        "--standalone",
        "--assume-yes-for-downloads",
        "--enable-plugin=pyqt5",
        f"--jobs={MAX_C_JOBS}",
        "--noinclude-pytest-mode=nofollow",
        "--noinclude-unittest-mode=nofollow",
        "--include-package=PyQt5",
        f"--output-dir={BUILD_EXE_DIR}",
        f"--output-filename={EXE_FILENAME}",
        f"--company-name={COMPANY_NAME}",
        f"--product-name={APP_NAME}",
        f"--file-description={FILE_DESCRIPTION}",
        f"--file-version={VERSION}",
        f"--product-version={VERSION}",
    ]

    for target in NOFOLLOW_IMPORTS:
        cmd.append(f"--nofollow-import-to={target}")

    if DISABLE_CONSOLE:
        cmd.append("--windows-console-mode=disable")

    icon_file = root / ICON_PATH
    if icon_file.is_file():
        cmd.append(f"--windows-icon-from-ico={ICON_PATH}")

    assets_dir = root / ASSETS_DIR
    if assets_dir.is_dir():
        cmd.append(f"--include-data-dir={ASSETS_DIR}={ASSETS_DIR}")

    for mod in EXTRA_INCLUDE_MODULES:
        cmd.append(f"--include-module={mod}")
    for pkg in EXTRA_INCLUDE_PACKAGES:
        cmd.append(f"--include-package={pkg}")

    cmd.append(ENTRYPOINT)
    run_cmd(cmd, cwd=root)


def copy_pyd_to_dist(root: Path) -> Path:
    print("=== Krok 3/3: Kopiowanie .pyd do folderu wynikowego ===")
    dist_dir = root / DIST_DIR
    dst_modules = dist_dir / MODULES_DIR
    dst_modules.mkdir(parents=True, exist_ok=True)

    src_pyd_dir = root / BUILD_PYD_DIR
    pyd_files = list(src_pyd_dir.glob("*.pyd"))
    if not pyd_files:
        print(f"[BŁĄD] Nie znaleziono żadnych plików .pyd w: {src_pyd_dir}")
        sys.exit(1)

    for pyd in pyd_files:
        shutil.copy2(pyd, dst_modules / pyd.name)
        print(f"  + {MODULES_DIR}/{pyd.name}")

    init_file = src_pyd_dir / "__init__.py"
    if init_file.is_file():
        shutil.copy2(init_file, dst_modules / "__init__.py")
        print(f"  + {MODULES_DIR}/__init__.py")

    exe_path = dist_dir / EXE_FILENAME
    print(f"[GOTOWE] Wynik buildu: {exe_path}")
    return exe_path


def main() -> None:
    root = Path(__file__).resolve().parent
    check_nuitka()
    if not SKIP_PYD_BUILD:
        compile_modules_to_pyd(root)
    compile_launcher_to_exe(root)
    exe_path = copy_pyd_to_dist(root)

    if AUTO_LAUNCH and exe_path.is_file():
        print(f"Uruchamianie: {exe_path}")
        subprocess.Popen([str(exe_path)], cwd=exe_path.parent)


if __name__ == "__main__":
    main()