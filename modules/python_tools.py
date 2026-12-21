import json
import os
import re
import shutil
import subprocess
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path

from PyQt5.QtCore import QThread, pyqtSignal

from .config import PythonToolsConfig, is_self_executable

_OPEN_FENCE_RE = re.compile(r"^\s*(`{3,})\s*([^\r\n`]*?)\s*$")
_PYTHON_RUN_TAGS = {
    "python-run",
    "run-python",
    "py-run",
    "tool-python",
    "python:run",
    "python_run",
    "execute-python",
}
_PYTHON_PLAIN_TAGS = {"python", "py", "python3"}
_FILE_TAG_RE = re.compile(r"^(?:file|save|save-file|download|plik)\s*[:=]\s*(.+)$", re.IGNORECASE)
_BAD_WIN_CHARS_RE = re.compile(r'[<>:"/\\|?*\x00-\x1f]')

EXECUTABLE_EXTS = {
    ".exe", ".bat", ".cmd", ".ps1", ".psm1", ".vbs", ".vbe",
    ".js", ".jse", ".wsf", ".wsh", ".msi", ".scr", ".reg", ".com", ".dll",
}

_PROBE_LIBS: list[tuple[str, str]] = [
    ("pandas", "pandas"),
    ("numpy", "numpy"),
    ("openpyxl", "openpyxl"),
    ("matplotlib", "matplotlib"),
    ("reportlab", "reportlab"),
    ("fitz", "pymupdf"),
    ("docx", "python-docx"),
    ("pptx", "python-pptx"),
    ("PIL", "pillow"),
    ("pypdf", "pypdf"),
]


@dataclass
class ToolAction:
    kind: str
    content: str
    filename: str = ""
    explicit: bool = True


@dataclass
class ExecutionReport:
    ok: bool
    summary: str
    stdout: str = ""
    stderr: str = ""
    saved_files: list[Path] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)
    exit_code: int = 0
    timed_out: bool = False


def sanitize_filename(raw_name: str) -> str:
    cleaned = raw_name.strip().strip('"').strip("'").strip("`").strip()
    cleaned = cleaned.replace("\\", "/")
    base = Path(cleaned).name.strip()
    base = _BAD_WIN_CHARS_RE.sub("_", base).strip(" .")
    if not base or base in (".", ".."):
        return ""
    return base


def is_executable_ext(filename: str) -> bool:
    return Path(filename).suffix.lower() in EXECUTABLE_EXTS


def resolve_python_exe(python_exe: Path | None) -> Path | None:
    if python_exe is None or str(python_exe).strip() in ("", "."):
        return None
    if is_self_executable(python_exe):
        return None
    if python_exe.is_file():
        return python_exe
    if len(python_exe.parts) == 1:
        found = shutil.which(str(python_exe))
        if found:
            cand = Path(found).resolve()
            if not is_self_executable(cand):
                return cand
    return None


def _iter_fenced_blocks(text: str) -> list[tuple[str, str]]:
    blocks: list[tuple[str, str]] = []
    lines = text.replace("\r\n", "\n").replace("\r", "\n").split("\n")
    in_fence = False
    fence_len = 0
    info = ""
    buf: list[str] = []

    for line in lines:
        if not in_fence:
            m = _OPEN_FENCE_RE.match(line)
            if m:
                in_fence = True
                fence_len = len(m.group(1))
                info = m.group(2).strip()
                buf = []
        else:
            if re.match(rf"^\s*`{{{fence_len},}}\s*$", line):
                blocks.append((info, "\n".join(buf)))
                in_fence = False
                fence_len = 0
                info = ""
                buf = []
            else:
                buf.append(line)
    return blocks


def parse_tool_actions(markdown_text: str) -> list[ToolAction]:
    actions: list[ToolAction] = []
    for info, body in _iter_fenced_blocks(markdown_text):
        stripped_info = info.strip()
        if not stripped_info:
            continue
        first_tok = stripped_info.split()[0].lower()
        if first_tok in _PYTHON_RUN_TAGS:
            if body.strip():
                actions.append(ToolAction(kind="python", content=body.strip("\n"), explicit=True))
            continue

        m_file = _FILE_TAG_RE.match(stripped_info)
        if m_file:
            fname = sanitize_filename(m_file.group(1))
            if fname:
                actions.append(ToolAction(kind="file", content=body, filename=fname, explicit=True))
    return actions


def extract_fallback_python_blocks(markdown_text: str) -> list[ToolAction]:
    blocks: list[ToolAction] = []
    for info, body in _iter_fenced_blocks(markdown_text):
        if not info.strip():
            continue
        first_tok = info.strip().split()[0].lower()
        if first_tok in _PYTHON_PLAIN_TAGS and body.strip():
            blocks.append(ToolAction(kind="python", content=body.strip("\n"), explicit=False))
    return blocks


def save_direct_file(action: ToolAction, output_dir: Path, max_bytes: int) -> tuple[bool, Path | None, str]:
    fname = sanitize_filename(action.filename)
    if not fname:
        return False, None, f"Nieprawidłowa nazwa pliku: {action.filename!r}"
    data = action.content.encode("utf-8")
    if len(data) > max(1024, max_bytes):
        return False, None, f"Plik '{fname}' przekracza limit {max_bytes} B."
    try:
        output_dir.mkdir(parents=True, exist_ok=True)
        root = output_dir.resolve()
        target = (root / fname).resolve()
        if not target.is_relative_to(root):
            return False, None, f"Odrzucono zapis poza folderem wyjściowym: {fname}"
        target.write_bytes(data)
        return True, target, ""
    except Exception as exc:
        return False, None, f"Błąd zapisu '{fname}': {exc}"


def build_tool_prompt_addon(py_cfg: PythonToolsConfig) -> str:
    base = (
        "Masz lokalne narzędzie do przygotowywania plików do pobrania w folderze roboczym (cwd).\n"
        "- Do generowania plików binarnych/wykresów/obliczeń (np. .xlsx, .pdf, .docx, .png, .zip, obróbka danych) "
        "użyj bloku:\n"
        "```python-run\n"
        "# zapisuj pliki po samej nazwie (np. 'raport.xlsx')\n"
        "```\n"
        "- Do prostych plików tekstowych (.csv, .md, .html, .json, .txt, .svg) możesz użyć bloku:\n"
        "```file:nazwa.ext\n"
        "zawartość pliku\n"
        "```\n"
        "- Zwykłe przykłady kodu pokazuj w ```python (nie uruchamiają się automatycznie). "
        "Gdy używasz ```python-run, nie używaj input() ani plt.show() — zamiast tego zapisz plik przez savefig(). "
        "Lista ścieżek załączonych plików jest też dostępna w os.environ['GEMMA_INPUT_FILES'] (JSON)."
    )
    if py_cfg.extra_instruction.strip():
        return f"{base}\n{py_cfg.extra_instruction.strip()}"
    return base


def _truncate_log(text: str, max_chars: int) -> str:
    s = (text or "").strip()
    if max_chars <= 0 or len(s) <= max_chars:
        return s
    keep = max(120, max_chars - 60)
    return s[:keep] + f"\n...[ucięto, łącznie {len(s)} zn.]"


def _format_size(num_bytes: int) -> str:
    if num_bytes < 1024:
        return f"{num_bytes} B"
    if num_bytes < 1024 * 1024:
        return f"{num_bytes / 1024:.1f} KB"
    return f"{num_bytes / (1024 * 1024):.1f} MB"


def format_feedback_prompt(report: ExecutionReport, max_stdout_chars: int) -> str:
    status = "TIMEOUT" if report.timed_out else ("OK" if report.ok else f"BŁĄD (kod={report.exit_code})")
    parts = [f"[WYNIK NARZĘDZIA PYTHON: {status}]"]

    if report.saved_files:
        flist = ", ".join(
            f"{p.name} ({_format_size(p.stat().st_size)})" if p.is_file() else p.name
            for p in report.saved_files
        )
        parts.append(f"Utworzone/zaktualizowane pliki: {flist}")

    if report.stdout.strip():
        parts.append("STDOUT:\n" + _truncate_log(report.stdout, max_stdout_chars))

    err_combined = "\n".join(x for x in [report.stderr.strip(), *report.errors] if x)
    if err_combined:
        parts.append("STDERR/BŁĘDY:\n" + _truncate_log(err_combined, max_stdout_chars))

    if report.ok:
        parts.append(
            "Podsumuj krótko wynik użytkownikowi po polsku i wskaż gotowe pliki do pobrania "
            "(nie uruchamiaj ponownie tego samego ```python-run)."
        )
    else:
        parts.append(
            "Przeanalizuj błąd i jeśli da się go poprawić, zwróć poprawiony kod w nowym bloku ```python-run."
        )
    return "\n\n".join(parts)


def _snapshot_dir(root: Path) -> dict[str, tuple[int, int]]:
    snap: dict[str, tuple[int, int]] = {}
    if not root.is_dir():
        return snap
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = [d for d in dirnames if d != "__pycache__"]
        dp = Path(dirpath)
        for fn in filenames:
            p = dp / fn
            try:
                st = p.stat()
                rel = p.relative_to(root).as_posix()
                snap[rel] = (st.st_mtime_ns, st.st_size)
            except OSError:
                continue
    return snap


def _creation_flags() -> int:
    return getattr(subprocess, "CREATE_NO_WINDOW", 0) if os.name == "nt" else 0


def _kill_proc_tree(proc: subprocess.Popen) -> None:
    if proc.poll() is not None:
        return
    if os.name == "nt":
        try:
            subprocess.run(
                ["taskkill", "/T", "/F", "/PID", str(proc.pid)],
                capture_output=True,
                timeout=5,
                creationflags=_creation_flags(),
            )
            return
        except Exception:
            pass
    try:
        proc.kill()
    except Exception:
        pass


def probe_python_env(python_exe: Path | None) -> str:
    resolved = resolve_python_exe(python_exe)
    if resolved is None:
        return (
            "Nie znaleziono interpretera Python. W wersji .exe wrzuć Python Embeddable "
            "do folderu 'python\\' obok aplikacji albo wskaż zainstalowany python.exe."
        )
    python_exe = resolved

    check_code = (
        "import importlib.util, json, sys\n"
        f"libs = {json.dumps(_PROBE_LIBS)}\n"
        "res = {pip: (importlib.util.find_spec(mod) is not None) for mod, pip in libs}\n"
        "print(json.dumps({'version': sys.version.split()[0], 'libs': res}))\n"
    )
    try:
        proc = subprocess.run(
            [str(python_exe), "-c", check_code],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=10,
            creationflags=_creation_flags(),
        )
    except Exception as exc:
        return f"Nie udało się uruchomić Pythona ({python_exe}):\n{exc}"

    if proc.returncode != 0:
        return f"Błąd uruchomienia (kod={proc.returncode}):\n{(proc.stderr or proc.stdout).strip()}"

    try:
        info = json.loads(proc.stdout.strip().splitlines()[-1])
    except Exception:
        return f"Nieoczekiwana odpowiedź z Pythona:\n{proc.stdout.strip()}"

    installed = [name for name, ok in info["libs"].items() if ok]
    missing = [name for name, ok in info["libs"].items() if not ok]

    lines = [
        f"Python: {info['version']} ({python_exe})",
        f"Zainstalowane ({len(installed)}): {', '.join(installed) if installed else 'brak'}",
        f"Brakujące ({len(missing)}): {', '.join(missing) if missing else 'brak — komplet!'}",
    ]
    if missing:
        lines.append(f"\nAby doinstalować brakujące:\n\"{python_exe}\" -m pip install {' '.join(missing)}")
    return "\n".join(lines)


class ToolExecutionWorker(QThread):

    finished_report = pyqtSignal(object)
    log_line = pyqtSignal(str)

    def __init__(
        self,
        actions: list[ToolAction],
        py_cfg: PythonToolsConfig,
        temp_dir: Path,
        input_files: list[Path],
        parent=None,
    ) -> None:
        super().__init__(parent)
        self._actions = list(actions)
        self._py_cfg = py_cfg
        self._temp_dir = temp_dir
        self._input_files = [p for p in input_files if p.is_file()]
        self._cancelled = False
        self._lock = threading.Lock()
        self._active_proc: subprocess.Popen | None = None

    def stop(self) -> None:
        self._cancelled = True
        with self._lock:
            if self._active_proc is not None:
                _kill_proc_tree(self._active_proc)

    def run(self) -> None:
        out_dir = self._py_cfg.output_dir
        try:
            out_dir.mkdir(parents=True, exist_ok=True)
            self._temp_dir.mkdir(parents=True, exist_ok=True)
        except Exception as exc:
            self.finished_report.emit(
                ExecutionReport(ok=False, summary="Błąd folderów roboczych", errors=[str(exc)], exit_code=-1)
            )
            return

        before = _snapshot_dir(out_dir)
        direct_saved: list[Path] = []
        stdout_parts: list[str] = []
        stderr_parts: list[str] = []
        errors: list[str] = []
        ok = True
        exit_code = 0
        timed_out = False

        env = os.environ.copy()
        env["PYTHONIOENCODING"] = "utf-8"
        env["PYTHONUTF8"] = "1"
        env["MPLBACKEND"] = "Agg"
        env["GEMMA_OUTPUT_DIR"] = str(out_dir.resolve())
        env["GEMMA_INPUT_FILES"] = json.dumps(
            [str(p.resolve()) for p in self._input_files],
            ensure_ascii=False,
        )
        env["AGENT_OUTPUT_DIR"] = env["GEMMA_OUTPUT_DIR"]
        env["AGENT_INPUT_FILES"] = env["GEMMA_INPUT_FILES"]

        py_exe = resolve_python_exe(self._py_cfg.python_exe)
        timeout_sec = max(5, int(self._py_cfg.timeout_sec))

        for idx, action in enumerate(self._actions, start=1):
            if self._cancelled:
                errors.append("Przerwano przez użytkownika.")
                ok = False
                break

            if action.kind == "file":
                saved_ok, target, err = save_direct_file(action, out_dir, self._py_cfg.max_file_write_bytes)
                if saved_ok and target is not None:
                    direct_saved.append(target)
                    self.log_line.emit(f"[python-tools] Zapisano plik: {target}\n")
                else:
                    ok = False
                    errors.append(err)
                    self.log_line.emit(f"[python-tools] BŁĄD zapisu: {err}\n")
                continue

            if py_exe is None:
                ok = False
                exit_code = -1
                hint = self._py_cfg.python_exe or "nie ustawiono"
                msg = (
                    f"Nie znaleziono interpretera Python ({hint}). "
                    "Wskaż python.exe w ustawieniach albo umieść Python Embeddable w folderze 'python\\'."
                )
                errors.append(msg)
                self.log_line.emit(f"[python-tools] BŁĄD: {msg}\n")
                break

            tmp_script = self._temp_dir / f"_gemma_run_{int(time.time() * 1000)}_{idx}.py"
            try:
                tmp_script.write_text(action.content, encoding="utf-8")
                self.log_line.emit(f"[python-tools] Uruchamianie skryptu #{idx} w {out_dir}…\n")
                proc = subprocess.Popen(
                    [str(py_exe), str(tmp_script)],
                    cwd=str(out_dir),
                    env=env,
                    stdout=subprocess.PIPE,
                    stderr=subprocess.PIPE,
                    text=True,
                    encoding="utf-8",
                    errors="replace",
                    creationflags=_creation_flags(),
                )
                with self._lock:
                    self._active_proc = proc

                try:
                    out, err = proc.communicate(timeout=timeout_sec)
                except subprocess.TimeoutExpired:
                    timed_out = True
                    ok = False
                    exit_code = -1
                    _kill_proc_tree(proc)
                    try:
                        out, err = proc.communicate(timeout=3)
                    except Exception:
                        out, err = "", ""
                    msg = f"Przekroczono limit czasu ({timeout_sec} s) — zatrzymano skrypt #{idx}."
                    errors.append(msg)
                    self.log_line.emit(f"[python-tools] TIMEOUT: {msg}\n")
                    if out:
                        stdout_parts.append(out)
                    if err:
                        stderr_parts.append(err)
                    break
                finally:
                    with self._lock:
                        self._active_proc = None

                if out:
                    stdout_parts.append(out)
                    self.log_line.emit(out if out.endswith("\n") else out + "\n")
                if err:
                    stderr_parts.append(err)
                    self.log_line.emit(err if err.endswith("\n") else err + "\n")

                if self._cancelled:
                    ok = False
                    exit_code = -1
                    errors.append("Przerwano wykonanie przez użytkownika.")
                    break

                if proc.returncode != 0:
                    ok = False
                    exit_code = proc.returncode
                    self.log_line.emit(f"[python-tools] Błąd skryptu #{idx} (kod={exit_code})\n")
                    break
            except Exception as exc:
                ok = False
                exit_code = -1
                errors.append(f"Błąd uruchamiania Pythona: {exc}")
                self.log_line.emit(f"[python-tools] BŁĄD: {exc}\n")
                break
            finally:
                try:
                    tmp_script.unlink(missing_ok=True)
                except Exception:
                    pass

        after = _snapshot_dir(out_dir)
        changed: list[tuple[int, Path]] = []
        for rel, sig in after.items():
            if rel not in before or before[rel] != sig:
                p = (out_dir / rel).resolve()
                if p.is_file():
                    changed.append((sig[0], p))
        changed.sort(key=lambda item: item[0], reverse=True)

        seen: set[Path] = set()
        saved_files: list[Path] = []
        for p in [*(item[1] for item in changed), *(d.resolve() for d in direct_saved)]:
            if p not in seen and p.is_file():
                seen.add(p)
                saved_files.append(p)
        saved_files = saved_files[: max(1, self._py_cfg.max_output_files)]

        if timed_out:
            summary = f"Timeout ({timeout_sec} s) podczas wykonywania Pythona"
        elif not ok:
            summary = f"Błąd wykonania Python (kod={exit_code})"
        elif saved_files:
            summary = f"Gotowe — utworzono/zaktualizowano plików: {len(saved_files)}"
        else:
            summary = "Python zakończył pracę (brak nowych plików)"

        self.finished_report.emit(
            ExecutionReport(
                ok=ok,
                summary=summary,
                stdout="\n".join(stdout_parts),
                stderr="\n".join(stderr_parts),
                saved_files=saved_files,
                errors=errors,
                exit_code=exit_code,
                timed_out=timed_out,
            )
        )