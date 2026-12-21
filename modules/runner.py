import codecs
import hashlib
import re
import shlex
from enum import Enum, auto
from pathlib import Path

from PyQt5.QtCore import QObject, QProcess, QTimer, Qt, pyqtSignal
from PyQt5.QtGui import QColor, QImage, QPainter

from .config import FilesAndLimitsConfig, InferenceConfig, PythonToolsConfig, WebSearchConfig
from .file_extractor import extract_file
from .python_tools import build_tool_prompt_addon
from .storage import ChatMessage
from .web_search import build_web_prompt_addon

_ANSI_RE = re.compile(r"\x1b\[[0-9;?]*[a-zA-Z]")
_CTRL_CHARS_RE = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f]")
_PROMPT_END_RE = re.compile(r"(?:^|\n)> $")
_IMAGE_ERR_RE = re.compile(
    r"(failed to decode|failed to load|unable to load|video_open:|ffmpeg_open:|"
    r"mtmd_helper_bitmap_init_impl:\s*failed|cannot open|no such file|unknown command)",
    re.IGNORECASE,
)
_CTX_ERR_RE = re.compile(
    r"(failed to find a memory slot|unable to eval text chunk|failed to decode text|context.*full)",
    re.IGNORECASE,
)


class _State(Enum):
    STOPPED = auto()
    STARTING = auto()
    CLEARING = auto()
    LOADING_IMAGES = auto()
    GENERATING = auto()
    IDLE = auto()


def _convert_with_qt(src: Path, dst: Path, max_side: int) -> bool:
    qimg = QImage(str(src))
    if qimg.isNull():
        return False
    if qimg.width() > max_side or qimg.height() > max_side:
        qimg = qimg.scaled(max_side, max_side, Qt.KeepAspectRatio, Qt.SmoothTransformation)
    if qimg.hasAlphaChannel():
        canvas = QImage(qimg.size(), QImage.Format_RGB32)
        canvas.fill(QColor(255, 255, 255))
        painter = QPainter(canvas)
        painter.drawImage(0, 0, qimg)
        painter.end()
        qimg = canvas.convertToFormat(QImage.Format_RGB888)
    else:
        qimg = qimg.convertToFormat(QImage.Format_RGB888)
    return bool(qimg.save(str(dst), "PNG")) and dst.is_file() and dst.stat().st_size > 0


def _prepare_image_for_cli(src: Path, files_cfg: FilesAndLimitsConfig) -> Path:
    files_cfg.temp_media_dir.mkdir(parents=True, exist_ok=True)
    max_side = max(64, files_cfg.max_image_side_px)
    st = src.stat()
    sig = f"{src.resolve()}|{st.st_size}|{st.st_mtime_ns}|{max_side}"
    digest = hashlib.sha1(sig.encode("utf-8", errors="ignore")).hexdigest()[:12]
    dst = files_cfg.temp_media_dir / f"img_{digest}.png"

    if dst.is_file() and dst.stat().st_size > 0:
        return dst

    pil_err: Exception | None = None
    try:
        from PIL import Image, ImageOps

        with Image.open(src) as im:
            if getattr(im, "is_animated", False):
                im.seek(0)
            im = ImageOps.exif_transpose(im)
            if im.mode in ("RGBA", "LA") or (im.mode == "P" and "transparency" in im.info):
                rgba = im.convert("RGBA")
                bg = Image.new("RGB", rgba.size, (255, 255, 255))
                bg.paste(rgba, mask=rgba.split()[3])
                im = bg
            else:
                im = im.convert("RGB")
            im.thumbnail((max_side, max_side))
            im.save(dst, format="PNG")
        if dst.is_file() and dst.stat().st_size > 0:
            return dst
    except Exception as exc:
        pil_err = exc

    if _convert_with_qt(src, dst, max_side):
        return dst

    hint = f" (Pillow: {pil_err})" if pil_err else ""
    raise RuntimeError(
        f"Nie udało się przekonwertować obrazu '{src.name}' do PNG{hint}. "
        "Zainstaluj Pillow w środowisku Python: pip install pillow"
    )


def _estimate_tokens(text: str, chars_per_token: float) -> int:
    if not text:
        return 0
    cpt = max(0.5, chars_per_token)
    return max(1, int(len(text) / cpt) + 1)


def _truncate_text(text: str, max_chars: int, label: str) -> tuple[str, bool]:
    if max_chars <= 0:
        return "", bool(text)
    if len(text) <= max_chars:
        return text, False
    note = f"\n...[{label} ucięto do ~{max_chars} znaków, aby zmieścić w -c]"
    keep = max(80, max_chars - len(note))
    return text[:keep] + note, True


class LlamaProcessRunner(QObject):
    assistant_text_updated = pyqtSignal(str)
    stderr_chunk = pyqtSignal(str)
    status_changed = pyqtSignal(str)
    turn_finished = pyqtSignal(str, bool, str)
    validation_failed = pyqtSignal(str)

    def __init__(self, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self._process = QProcess(self)
        self._process.setProcessChannelMode(QProcess.SeparateChannels)
        self._process.readyReadStandardOutput.connect(self._on_stdout)
        self._process.readyReadStandardError.connect(self._on_stderr)
        self._process.finished.connect(self._on_finished)
        self._process.errorOccurred.connect(self._on_process_error)

        self._stdout_decoder = codecs.getincrementaldecoder("utf-8")(errors="replace")
        self._stderr_decoder = codecs.getincrementaldecoder("utf-8")(errors="replace")

        self._settle_timer = QTimer(self)
        self._settle_timer.setSingleShot(True)
        self._settle_timer.timeout.connect(self._on_prompt_settled)

        self._state = _State.STOPPED
        self._stdout_buf = ""
        self._step_stderr = ""
        self._active_launch_key: tuple | None = None
        self._active_model_name = "Model"
        self._active_cli_name = "llama-cli.exe"
        self._loaded_conv_id: str | None = None
        self._active_conv_id: str | None = None
        self._current_image_name = ""

        self._session_tokens_used = 0
        self._last_turn_tokens = 0
        self._active_chars_per_token = 2.5

        self._pending_clear = False
        self._pending_images: list[tuple[Path, str]] = []
        self._pending_prompt: str | None = None

        self._cancelling = False
        self._shutting_down = False

    @property
    def is_running(self) -> bool:
        return self._state in (
            _State.STARTING,
            _State.CLEARING,
            _State.LOADING_IMAGES,
            _State.GENERATING,
        )

    def mark_needs_clear(self) -> None:
        self._loaded_conv_id = None

    def validate(
        self,
        cfg: InferenceConfig,
        image_paths: list[Path] | None = None,
    ) -> list[str]:
        errs: list[str] = []
        cli_path = cfg.effective_cli_path

        if not cli_path.is_file():
            role = "multimodalnej (mmproj)" if cfg.has_vision else "tekstowej (bez mmproj)"
            errs.append(f"Brak binarki CLI {role}:\n{cli_path}")
        if not cfg.model_path.is_file():
            errs.append(f"Brak pliku modelu GGUF:\n{cfg.model_path}")

        if cfg.has_vision:
            assert cfg.mmproj_path is not None
            if not cfg.mmproj_path.is_file():
                errs.append(f"Brak pliku mmproj:\n{cfg.mmproj_path}")
        else:
            if image_paths:
                errs.append(
                    f"Profil „{cfg.active_label}” nie ma pliku mmproj (tryb tekstowy). "
                    "Usuń załączone obrazy albo przełącz na profil z wizją."
                )
            if cfg.is_mtmd_cli:
                errs.append(
                    f"{cli_path.name} wymaga pliku mmproj. Dla modelu tekstowego wskaż llama-cli.exe "
                    "w zakładce „Ścieżki i CLI” (albo jako nadpisanie CLI w profilu)."
                )

        for img in image_paths or []:
            if not img.is_file():
                errs.append(f"Brak obrazu:\n{img}")

        if cfg.extra_args.strip():
            try:
                shlex.split(cfg.extra_args)
            except ValueError as exc:
                errs.append(f"Niepoprawne dodatkowe flagi CLI: {exc}")
        return errs

    @staticmethod
    def _launch_key(cfg: InferenceConfig) -> tuple:
        return (
            str(cfg.effective_cli_path),
            str(cfg.model_path),
            str(cfg.mmproj_path) if cfg.mmproj_path else "",
            cfg.has_vision,
            cfg.is_mtmd_cli,
            cfg.ngl,
            cfg.max_tokens,
            cfg.ctx_size,
            cfg.use_sampling_overrides,
            round(cfg.temperature, 3),
            round(cfg.top_p, 3),
            cfg.top_k,
            round(cfg.repeat_penalty, 3),
            cfg.seed,
            cfg.threads,
            cfg.no_mmproj_offload if cfg.has_vision else False,
            cfg.extra_args.strip(),
        )

    @staticmethod
    def _flatten_for_stdin(text: str) -> str:
        clean = _CTRL_CHARS_RE.sub("", text)
        normalized = clean.replace("\r\n", "\n").replace("\r", "\n")
        return normalized.replace("\n", " \\n ").strip()

    def _build_prompt(
        self,
        cfg: InferenceConfig,
        files_cfg: FilesAndLimitsConfig,
        py_cfg: PythonToolsConfig | None,
        tool_input_files: list[Path],
        history: list[ChatMessage],
        user_prompt: str,
        prepared_files: list[tuple[str, str, str, bool]],
        has_images_now: bool,
        include_context: bool,
        max_prompt_chars: int,
        web_cfg: WebSearchConfig | None = None,
    ) -> str:
        tail_prefix = "Aktualne pytanie: " if include_context else ""
        if prepared_files and not has_images_now:
            file_hint = (
                "WAŻNE: Odpowiedz na podstawie treści załączonego pliku pomiędzy "
                "=== POCZĄTEK PLIKU === i === KONIEC PLIKU === (to jest dokument tekstowy, "
                "nie ma w tej wiadomości obrazu do opisania).\n"
            )
        else:
            file_hint = ""

        input_paths_hint = ""
        if py_cfg and py_cfg.enabled and tool_input_files:
            listed = ", ".join(f'r"{p}"' for p in tool_input_files)
            input_paths_hint = (
                f"Pliki lokalne dostępne do wczytania w bloku ```python-run: {listed}\n"
            )

        tail_body = f"{file_hint}{input_paths_hint}{tail_prefix}{user_prompt.strip()}"
        tail, _ = _truncate_text(tail_body, max(300, max_prompt_chars - 200), "pytanie")
        remaining = max(0, max_prompt_chars - len(tail) - 16)

        sys_part = ""
        if include_context and cfg.system_prompt.strip():
            sys_part, _ = _truncate_text(
                f"Instrukcja systemowa: {cfg.system_prompt.strip()}",
                min(remaining, 1400),
                "system prompt",
            )
            remaining = max(0, remaining - len(sys_part) - 8)

        tool_part = ""
        if include_context and py_cfg and py_cfg.enabled:
            tool_part, _ = _truncate_text(
                build_tool_prompt_addon(py_cfg),
                min(remaining, 1200),
                "instrukcja Python",
            )
            remaining = max(0, remaining - len(tool_part) - 8)

        web_part = ""
        if include_context and web_cfg and web_cfg.enabled:
            web_part, _ = _truncate_text(
                build_web_prompt_addon(web_cfg),
                min(remaining, 1200),
                "instrukcja Internet",
            )
            remaining = max(0, remaining - len(web_part) - 8)

        file_parts: list[str] = []
        if prepared_files:
            reserve_hist = min(1600, int(remaining * 0.22)) if include_context else 0
            files_budget = min(files_cfg.max_text_file_chars, max(450, remaining - reserve_hist))
            per_file = max(320, files_budget // len(prepared_files))
            for fname, extractor, ftext, src_trunc in prepared_files:
                overhead = len(fname) + len(extractor) + 90
                clipped, was_clipped = _truncate_text(ftext, max(120, per_file - overhead), "treść pliku")
                if src_trunc and not was_clipped:
                    clipped += "\n...[źródłowy plik przekroczył limit odczytu i został skrócony]"
                block = (
                    f"=== POCZĄTEK PLIKU: {fname} ({extractor}) ===\n"
                    f"{clipped}\n"
                    f"=== KONIEC PLIKU: {fname} ==="
                )
                file_parts.append(block)
                remaining = max(0, remaining - len(block) - 8)
                if was_clipped or src_trunc:
                    self.stderr_chunk.emit(
                        f"[runner] Skrócono '{fname}' do limitu kontekstu (-c {cfg.ctx_size}, wysłano {len(clipped)} zn.).\n"
                    )

        hist_part = ""
        if include_context and cfg.history_messages > 0 and remaining > 220 and files_cfg.max_history_chars > 0:
            hist_budget = min(files_cfg.max_history_chars, remaining - 30)
            recent_lines: list[str] = []
            used_chars = 0
            candidates = [x for x in history if x.role in ("user", "assistant")][-cfg.history_messages:]
            for m in reversed(candidates):
                who = "Użytkownik" if m.role == "user" else "Asystent"
                img_note = f" [załączono {len(m.images)} zdj.]" if m.images else ""
                file_note = f" [pliki: {', '.join(Path(f).name for f in m.files)}]" if m.files else ""
                line = f"{who}{img_note}{file_note}: {m.text.strip()}"
                if used_chars + len(line) > hist_budget:
                    break
                recent_lines.append(line)
                used_chars += len(line)
            if recent_lines:
                recent_lines.reverse()
                hist_part = "Historia rozmowy:\n" + "\n".join(recent_lines)

        sections = [p for p in [sys_part, tool_part, web_part, hist_part, *file_parts, tail] if p]
        return "\n\n".join(sections)

    def _build_launch_args(self, cfg: InferenceConfig) -> list[str]:
        args = ["-m", str(cfg.model_path)]
        if cfg.has_vision and cfg.mmproj_path is not None:
            args.extend(["--mmproj", str(cfg.mmproj_path)])

        args.extend([
            "-ngl", str(cfg.ngl),
            "-n", str(cfg.max_tokens),
            "-c", str(cfg.ctx_size),
        ])

        if cfg.use_sampling_overrides:
            args.extend([
                "--temp", f"{cfg.temperature:.2f}",
                "--top-p", f"{cfg.top_p:.2f}",
                "--top-k", str(cfg.top_k),
                "--repeat-penalty", f"{cfg.repeat_penalty:.2f}",
            ])
            if cfg.seed >= 0:
                args.extend(["-s", str(cfg.seed)])
            if cfg.threads > 0:
                args.extend(["-t", str(cfg.threads)])

        if cfg.has_vision and cfg.no_mmproj_offload:
            args.append("--no-mmproj-offload")

        if cfg.extra_args.strip():
            args.extend(shlex.split(cfg.extra_args))

        return args

    def start_turn(
        self,
        cfg: InferenceConfig,
        conv_id: str,
        history: list[ChatMessage],
        user_prompt: str,
        image_paths: list[Path],
        extra_files: list[Path],
        files_cfg: FilesAndLimitsConfig | None = None,
        py_cfg: PythonToolsConfig | None = None,
        tool_input_files: list[Path] | None = None,
        web_cfg: WebSearchConfig | None = None,
    ) -> bool:
        if self.is_running:
            self.validation_failed.emit("Model właśnie pracuje. Kliknij Stop, aby przerwać.")
            return False

        fcfg = files_cfg or FilesAndLimitsConfig()
        errors = self.validate(cfg, image_paths)
        if errors:
            self.validation_failed.emit("\n\n".join(errors))
            return False

        prepared_images: list[tuple[Path, str]] = []
        for img in image_paths:
            try:
                converted = _prepare_image_for_cli(img, fcfg)
                prepared_images.append((converted, img.name))
                if converted.resolve() != img.resolve():
                    self.stderr_chunk.emit(f"[media] {img.name} -> {converted}\n")
            except Exception as exc:
                self.stderr_chunk.emit(f"[media] BŁĄD: {exc}\n")
                self.validation_failed.emit(str(exc))
                return False

        prepared_files: list[tuple[str, str, str, bool]] = []
        for f in extra_files:
            res = extract_file(f, fcfg)
            if not res.ok:
                self.stderr_chunk.emit(f"[file] BŁĄD '{f.name}': {res.error}\n")
                self.validation_failed.emit(res.error)
                return False

            preview = res.text[:160].replace("\n", " ").strip()
            self.stderr_chunk.emit(f"[file] {f.name} -> {res.summary} | podgląd: {preview!r}\n")

            if res.image_paths:
                if cfg.has_vision:
                    for p_idx, img_p in enumerate(res.image_paths, start=1):
                        prepared_images.append((img_p, f"{f.name} (str. {p_idx})"))
                else:
                    self.stderr_chunk.emit(
                        f"[file] Pominięto {len(res.image_paths)} renderów stron ze skanu '{f.name}' "
                        f"(model „{cfg.active_label}” nie ma mmproj).\n"
                    )

            if res.text:
                prepared_files.append((f.name, res.extractor, res.text, res.was_truncated))

        cli_path = cfg.effective_cli_path
        key = self._launch_key(cfg)
        proc_alive = self._process.state() != QProcess.NotRunning and self._state == _State.IDLE

        if proc_alive and self._active_launch_key != key:
            self.stderr_chunk.emit("[runner] Zmiana modelu lub parametrów — restart procesu…\n")
            self.shutdown()
            proc_alive = False

        cpt = max(0.5, fcfg.chars_per_token)
        self._active_chars_per_token = cpt
        image_tokens = len(prepared_images) * fcfg.tokens_per_image
        reserve_out = min(cfg.max_tokens, max(512, cfg.ctx_size // 3))
        input_token_budget = max(600, cfg.ctx_size - reserve_out - image_tokens - 160)
        max_prompt_chars = min(fcfg.max_total_prompt_chars, int(input_token_budget * cpt))

        switching_conv = self._loaded_conv_id != conv_id
        need_ctx_reset = False
        if proc_alive and not switching_conv:
            rough_files = sum(min(len(t), fcfg.max_text_file_chars) for _, _, t, _ in prepared_files)
            rough_new = (
                _estimate_tokens(user_prompt, cpt)
                + _estimate_tokens("x" * rough_files, cpt)
                + image_tokens
                + 80
            )
            if self._session_tokens_used + rough_new + reserve_out > cfg.ctx_size:
                need_ctx_reset = True
                self.stderr_chunk.emit(
                    f"[runner] Kontekst bliski limitu (-c {cfg.ctx_size}). Czyszczenie sesji…\n"
                )

        if proc_alive and not cfg.is_mtmd_cli and (switching_conv or need_ctx_reset):
            self.stderr_chunk.emit("[runner] Reset sesji dla trybu tekstowego (restart llama-cli)…\n")
            self.shutdown()
            proc_alive = False

        include_context = (not proc_alive) or switching_conv or need_ctx_reset
        prompt_text = self._build_prompt(
            cfg=cfg,
            files_cfg=fcfg,
            py_cfg=py_cfg,
            tool_input_files=tool_input_files or [],
            history=history,
            user_prompt=user_prompt,
            prepared_files=prepared_files,
            has_images_now=bool(prepared_images),
            include_context=include_context,
            max_prompt_chars=max_prompt_chars,
            web_cfg=web_cfg,
        )

        self._last_turn_tokens = _estimate_tokens(prompt_text, cpt) + image_tokens + 40
        self.stderr_chunk.emit(
            f"[prompt] model={cfg.active_label} | szac. wejście ~{self._last_turn_tokens} tok., "
            f"zajęto ~{self._session_tokens_used}, ctx={cfg.ctx_size}, "
            f"include_ctx={include_context}, reset={need_ctx_reset}, img={len(prepared_images)}\n"
        )

        self._active_model_name = cfg.active_label
        self._active_cli_name = cli_path.name
        self._pending_prompt = self._flatten_for_stdin(prompt_text)
        self._pending_images = prepared_images
        self._pending_clear = proc_alive and cfg.is_mtmd_cli and (switching_conv or need_ctx_reset)
        self._active_conv_id = conv_id
        self._stdout_buf = ""
        self._step_stderr = ""

        if proc_alive:
            self._run_next_step()
            return True

        self._stdout_decoder.reset()
        self._stderr_decoder.reset()
        self._active_launch_key = key
        self._session_tokens_used = 0
        self._state = _State.STARTING

        args = self._build_launch_args(cfg)
        self.stderr_chunk.emit(f"[runner] Start: {cli_path.name} {' '.join(args)}\n")
        self.status_changed.emit(f"Ładowanie modelu {self._active_model_name} do VRAM…")
        self._process.setWorkingDirectory(str(cli_path.parent))
        self._process.start(str(cli_path), args)
        return True

    def cancel(self) -> None:
        if self._process.state() == QProcess.NotRunning:
            self._reset_runtime_state()
            return

        was_busy = self.is_running
        partial = self._strip_trailing_prompt(self._stdout_buf)
        self._cancelling = True
        try:
            self._settle_timer.stop()
            self._process.terminate()
            if not self._process.waitForFinished(1200):
                self._process.kill()
                self._process.waitForFinished(1000)
        finally:
            self._cancelling = False
            self._reset_runtime_state()

        if was_busy:
            text = f"{partial}\n\n[Przerwano]" if partial else "[Przerwano]"
            self.turn_finished.emit(text, False, "Przerwano — następna wiadomość zrestartuje model")

    def shutdown(self) -> None:
        if self._process.state() == QProcess.NotRunning:
            self._reset_runtime_state()
            return

        self._shutting_down = True
        try:
            self._settle_timer.stop()
            if self._state == _State.IDLE:
                self._write_line("/quit")
                if not self._process.waitForFinished(1000):
                    self._process.terminate()
                    if not self._process.waitForFinished(1000):
                        self._process.kill()
            else:
                self._process.terminate()
                if not self._process.waitForFinished(1000):
                    self._process.kill()
        finally:
            self._shutting_down = False
            self._reset_runtime_state()

    def _run_next_step(self) -> None:
        self._step_stderr = ""

        if self._pending_clear:
            self._pending_clear = False
            self._state = _State.CLEARING
            self._stdout_buf = ""
            self._session_tokens_used = 0
            self.status_changed.emit("Czyszczenie historii w modelu (/clear)…")
            self._write_line("/clear")
            return

        if self._pending_images:
            img_path, orig_name = self._pending_images.pop(0)
            self._current_image_name = orig_name
            self._state = _State.LOADING_IMAGES
            self._stdout_buf = ""
            self.status_changed.emit(f"Ładowanie obrazu: {orig_name}…")
            self.stderr_chunk.emit(f"[chat-mode] /image {img_path}\n")
            self._write_line(f"/image {img_path}")
            return

        if self._pending_prompt is not None:
            prompt = self._pending_prompt
            self._pending_prompt = None
            self._state = _State.GENERATING
            self._stdout_buf = ""
            self.status_changed.emit(f"{self._active_model_name} generuje odpowiedź…")
            self._write_line(prompt)
            return

        self._state = _State.IDLE

    def _write_line(self, line: str) -> None:
        self._process.write((line + "\n").encode("utf-8"))

    @staticmethod
    def _ends_with_prompt(text: str) -> bool:
        return bool(_PROMPT_END_RE.search(text))

    @staticmethod
    def _strip_trailing_prompt(text: str) -> str:
        return _PROMPT_END_RE.sub("", text).strip("\r\n")

    def _reset_runtime_state(self) -> None:
        self._settle_timer.stop()
        self._state = _State.STOPPED
        self._stdout_buf = ""
        self._step_stderr = ""
        self._active_launch_key = None
        self._loaded_conv_id = None
        self._active_conv_id = None
        self._current_image_name = ""
        self._session_tokens_used = 0
        self._last_turn_tokens = 0
        self._pending_clear = False
        self._pending_images.clear()
        self._pending_prompt = None

    def _on_stdout(self) -> None:
        raw = bytes(self._process.readAllStandardOutput())
        if not raw:
            return
        txt = self._stdout_decoder.decode(raw)
        if not txt:
            return

        txt = _ANSI_RE.sub("", txt).replace("\r\n", "\n")
        self._stdout_buf += txt

        if self._state == _State.GENERATING:
            self._settle_timer.stop()
            clean = self._strip_trailing_prompt(self._stdout_buf).lstrip("\n")
            if clean:
                self.assistant_text_updated.emit(clean)
            if self._ends_with_prompt(self._stdout_buf):
                self._settle_timer.start(150)
        elif self._state in (_State.STARTING, _State.CLEARING, _State.LOADING_IMAGES):
            self._settle_timer.stop()
            if self._ends_with_prompt(self._stdout_buf):
                self._settle_timer.start(120)

    def _on_prompt_settled(self) -> None:
        if not self._ends_with_prompt(self._stdout_buf):
            return

        if self._state == _State.STARTING:
            banner = self._strip_trailing_prompt(self._stdout_buf)
            if banner:
                self.stderr_chunk.emit(banner + "\n")
            self._stdout_buf = ""
            self._run_next_step()
            return

        if self._state == _State.CLEARING:
            info = self._strip_trailing_prompt(self._stdout_buf)
            if info:
                self.stderr_chunk.emit(info + "\n")
            self._stdout_buf = ""
            self._run_next_step()
            return

        if self._state == _State.LOADING_IMAGES:
            info = self._strip_trailing_prompt(self._stdout_buf)
            if info:
                self.stderr_chunk.emit(info + "\n")
            combined = f"{self._step_stderr}\n{info}"
            if _IMAGE_ERR_RE.search(combined):
                err_img = self._current_image_name or "obraz"
                self._stdout_buf = ""
                self._step_stderr = ""
                self._pending_images.clear()
                self._pending_prompt = None
                self._active_conv_id = None
                self._state = _State.IDLE
                msg = (
                    f"[Błąd wczytywania obrazu '{err_img}' przez {self._active_cli_name} — "
                    "zapytanie nie zostało wysłane. Sprawdź zakładkę Logi.]"
                )
                self.turn_finished.emit(msg, False, f"Błąd obrazu: {err_img}")
                return
            self._stdout_buf = ""
            self._step_stderr = ""
            self._run_next_step()
            return

        if self._state == _State.GENERATING:
            answer = self._strip_trailing_prompt(self._stdout_buf).strip()
            self._session_tokens_used += self._last_turn_tokens + _estimate_tokens(
                answer, self._active_chars_per_token
            )
            self._stdout_buf = ""
            self._step_stderr = ""
            self._loaded_conv_id = self._active_conv_id
            self._active_conv_id = None
            self._state = _State.IDLE
            self.turn_finished.emit(
                answer,
                True,
                f"Gotowy ({self._active_model_name}, szac. kontekst ~{self._session_tokens_used} tok.)",
            )

    def _on_stderr(self) -> None:
        raw = bytes(self._process.readAllStandardError())
        if raw:
            txt = self._stderr_decoder.decode(raw)
            if txt:
                clean = _ANSI_RE.sub("", txt).replace("\r\n", "\n")
                self._step_stderr += clean
                self.stderr_chunk.emit(clean)

    def _on_finished(self, exit_code: int, exit_status: QProcess.ExitStatus) -> None:
        out_tail = self._stdout_decoder.decode(b"", final=True)
        if out_tail:
            self._stdout_buf += _ANSI_RE.sub("", out_tail).replace("\r\n", "\n")
        err_tail = self._stderr_decoder.decode(b"", final=True)
        if err_tail:
            clean_err = _ANSI_RE.sub("", err_tail).replace("\r\n", "\n")
            self._step_stderr += clean_err
            self.stderr_chunk.emit(clean_err)

        if self._cancelling or self._shutting_down:
            return

        was_busy = self.is_running
        prev_state = self._state.name
        step_err = self._step_stderr
        partial = self._strip_trailing_prompt(self._stdout_buf)
        cli_name = self._active_cli_name
        self._reset_runtime_state()

        self.stderr_chunk.emit(
            f"[runner] Proces zakończony (kod={exit_code}, stan_przed={prev_state}, status={exit_status})\n"
        )

        if was_busy:
            if _CTX_ERR_RE.search(step_err):
                fallback = (
                    f"[Przekroczono limit kontekstu (-c) w {cli_name}. "
                    "Zwiększ rozmiar kontekstu w zakładce Ustawienia lub wyślij krótszy plik.]"
                )
                self.turn_finished.emit(fallback, False, "Przekroczono kontekst (-c) — proces zresetowany")
            else:
                fallback = partial or f"[Proces zakończył się nieoczekiwanie, kod={exit_code} — sprawdź Logi]"
                self.turn_finished.emit(fallback, False, f"Zakończono z błędem (kod={exit_code})")

    def _on_process_error(self, error: QProcess.ProcessError) -> None:
        if error == QProcess.FailedToStart and not self._cancelling and not self._shutting_down:
            msg = f"Nie udało się uruchomić {self._active_cli_name} (sprawdź ścieżkę i DLL-ki CUDA/Vulkan)."
            self._reset_runtime_state()
            self.stderr_chunk.emit(msg + "\n")
            self.turn_finished.emit(f"[Błąd: {msg}]", False, "Błąd uruchamiania procesu")