from pathlib import Path

from PyQt5.QtCore import QEvent, QPoint, QRect, QSize, QTimer, Qt, pyqtSignal
from PyQt5.QtGui import QColor, QCursor, QFont, QIcon, QPainter, QPen, QPixmap, QTextOption
from PyQt5.QtWidgets import (
    QAction,
    QApplication,
    QDialog,
    QFileDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QListWidget,
    QMenu,
    QPlainTextEdit,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QStyle,
    QStyledItemDelegate,
    QTextEdit,
    QVBoxLayout,
    QWidget,
    QAbstractSlider,
    QLineEdit,
)

from .config import AppearanceSettings, SUPPORTED_IMAGE_EXTS, SUPPORTED_TEXT_EXTS
from .markdown_parser import (
    CodeSyntaxHighlighter,
    ContentBlock,
    display_lang_name,
    is_prose_fence,
    markdown_to_html,
    parse_blocks,
)
from .storage import ChatMessage
from .theme import get_palette


def _text_width(fm, text: str) -> int:
    if hasattr(fm, "horizontalAdvance"):
        return fm.horizontalAdvance(text)
    return fm.width(text)


def _iter_doc_blocks(doc):
    block = doc.begin()
    while block.isValid():
        yield block
        block = block.next()


class ImagePreviewDialog(QDialog):
    def __init__(self, image_path: str, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setWindowTitle(Path(image_path).name)
        self.resize(900, 680)
        self._pixmap = QPixmap(image_path)

        lay = QVBoxLayout(self)
        lay.setContentsMargins(12, 12, 12, 12)
        self._lbl = QLabel()
        self._lbl.setAlignment(Qt.AlignCenter)
        lay.addWidget(self._lbl, 1)
        self._refresh()

    def _refresh(self) -> None:
        if self._pixmap.isNull():
            self._lbl.setText("Nie udało się wczytać obrazu.")
            return
        target = self._lbl.size()
        if target.width() < 20 or target.height() < 20:
            target = self.size()
        self._lbl.setPixmap(self._pixmap.scaled(target, Qt.KeepAspectRatio, Qt.SmoothTransformation))

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        self._refresh()


class ClickableThumb(QLabel):
    def __init__(self, image_path: str, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._path = image_path
        self.setObjectName("ThumbLabel")
        self.setCursor(Qt.PointingHandCursor)
        self.setToolTip(f"Kliknij, aby powiększyć:\n{image_path}")
        pm = QPixmap(image_path)
        if not pm.isNull():
            self.setPixmap(pm.scaled(200, 134, Qt.KeepAspectRatio, Qt.SmoothTransformation))
        else:
            self.setText(Path(image_path).name)

    def mousePressEvent(self, event) -> None:
        if event.button() == Qt.LeftButton and Path(self._path).is_file():
            dlg = ImagePreviewDialog(self._path, self.window())
            dlg.exec_()
        super().mousePressEvent(event)


class CodeBlockWidget(QFrame):
    def __init__(
        self,
        code: str,
        lang: str,
        appearance: AppearanceSettings,
        closed: bool = True,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.setObjectName("CodeCard")
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Minimum)

        self._raw_code = code
        self._lang = lang
        self._appearance = appearance
        self._closed = closed

        self._height_timer = QTimer(self)
        self._height_timer.setSingleShot(True)
        self._height_timer.timeout.connect(self.update_height)

        self._copy_timer = QTimer(self)
        self._copy_timer.setSingleShot(True)
        self._copy_timer.timeout.connect(lambda: self.btn_copy.setText("Kopiuj"))

        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)

        header = QFrame()
        header.setObjectName("CodeHeader")
        h_lay = QHBoxLayout(header)
        h_lay.setContentsMargins(12, 6, 8, 6)
        h_lay.setSpacing(8)

        self.lbl_lang = QLabel()
        self.lbl_lang.setObjectName("CodeLangLabel")
        self.lbl_meta = QLabel()
        self.lbl_meta.setObjectName("CodeMetaLabel")

        self.btn_copy = QPushButton("Kopiuj")
        self.btn_copy.setObjectName("CopyBtn")
        self.btn_copy.setCursor(Qt.PointingHandCursor)
        self.btn_copy.clicked.connect(self._copy_to_clipboard)

        h_lay.addWidget(self.lbl_lang)
        h_lay.addWidget(self.lbl_meta)
        h_lay.addStretch()
        h_lay.addWidget(self.btn_copy)
        root.addWidget(header)

        self.editor = QPlainTextEdit()
        self.editor.setFocusPolicy(Qt.ClickFocus)
        self.editor.setReadOnly(True)
        self.editor.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        self.editor.setFrameStyle(QFrame.NoFrame)
        self.editor.document().setDocumentMargin(10)
        self.editor.setTabStopDistance(28)

        palette = get_palette(appearance)
        self._highlighter = CodeSyntaxHighlighter(
            self.editor.document(),
            lang=lang,
            palette=palette,
            enabled=appearance.syntax_highlight,
        )
        root.addWidget(self.editor)

        self._apply_editor_mode()
        self.set_code(code, lang, closed)

    def _is_wrapped(self) -> bool:
        return is_prose_fence(self._lang) or self._appearance.wrap_code_lines

    def _apply_editor_mode(self) -> None:
        if is_prose_fence(self._lang):
            self.editor.setObjectName("TextCardEditor")
        else:
            self.editor.setObjectName("CodeEditor")

        if self._is_wrapped():
            self.editor.setWordWrapMode(QTextOption.WrapAtWordBoundaryOrAnywhere)
            self.editor.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        else:
            self.editor.setWordWrapMode(QTextOption.NoWrap)
            self.editor.setHorizontalScrollBarPolicy(Qt.ScrollBarAsNeeded)

        self.editor.style().unpolish(self.editor)
        self.editor.style().polish(self.editor)

    def set_code(self, code: str, lang: str, closed: bool = True) -> None:
        lang_changed = lang != self._lang
        self._raw_code = code
        self._lang = lang
        self._closed = closed

        self.lbl_lang.setText(display_lang_name(lang))
        line_count = len(code.split("\n")) if code else 0
        if not closed:
            self.lbl_meta.setText(f"·  {line_count} linii (piszę…)")
        else:
            suffix = (
                "linia"
                if line_count == 1
                else (
                    "linie"
                    if 2 <= line_count % 10 <= 4 and not 12 <= line_count % 100 <= 14
                    else "linii"
                )
            )
            self.lbl_meta.setText(f"·  {line_count} {suffix}")

        if lang_changed:
            self._apply_editor_mode()
            palette = get_palette(self._appearance)
            self._highlighter.configure(lang, palette, self._appearance.syntax_highlight)

        if self.editor.toPlainText() != code:
            sb_v = self.editor.verticalScrollBar().value()
            sb_h = self.editor.horizontalScrollBar().value()
            self.editor.setPlainText(code)
            self.editor.verticalScrollBar().setValue(sb_v)
            self.editor.horizontalScrollBar().setValue(sb_h)

        if self.editor.viewport().width() >= 120:
            self.update_height()
        else:
            self._height_timer.start(0)

    def apply_appearance(self, appearance: AppearanceSettings) -> None:
        self._appearance = appearance
        self._apply_editor_mode()
        palette = get_palette(appearance)
        self._highlighter.configure(self._lang, palette, appearance.syntax_highlight)
        self._height_timer.start(0)

    def update_height(self) -> None:
        doc = self.editor.document()
        fm = self.editor.fontMetrics()
        vp_w = max(120, self.editor.viewport().width())

        if self._is_wrapped():
            doc.setTextWidth(vp_w)
            layout = doc.documentLayout()
            total_h = 0
            for block in _iter_doc_blocks(doc):
                total_h += max(fm.lineSpacing(), int(layout.blockBoundingRect(block).height()))
            total_h += 24
        else:
            if doc.textWidth() != -1:
                doc.setTextWidth(-1)
            line_h = fm.lineSpacing()
            lines = max(1, doc.blockCount())
            total_h = lines * line_h + 24
            max_line_px = max((_text_width(fm, b.text()) for b in _iter_doc_blocks(doc)), default=0)
            if max_line_px + 28 > vp_w:
                total_h += self.editor.horizontalScrollBar().sizeHint().height() + 4

        target = max(46, min(620, total_h))
        if self.editor.height() != target or self.editor.minimumHeight() != target:
            self.editor.setFixedHeight(target)

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        self._height_timer.start(0)

    def _copy_to_clipboard(self) -> None:
        QApplication.clipboard().setText(self._raw_code)
        self.btn_copy.setText("Skopiowano ✓")
        self._copy_timer.start(1400)


class MessageBubble(QFrame):
    def __init__(
        self,
        msg: ChatMessage,
        appearance: AppearanceSettings,
        parent: QWidget | None = None,
        assistant_name: str = "Asystent",
    ) -> None:
        super().__init__(parent)
        self._msg = msg
        self._raw_text = msg.text
        self._appearance = appearance
        self._assistant_name = (assistant_name or "Asystent").strip() or "Asystent"
        self._is_user = msg.role == "user"

        self._copy_timer = QTimer(self)
        self._copy_timer.setSingleShot(True)
        self._copy_timer.timeout.connect(lambda: self._btn_copy_all.setText("Kopiuj całość"))

        self._rendered_blocks: list[ContentBlock] = []
        self._block_widgets: list[QWidget] = []

        self.setObjectName("UserBubble" if self._is_user else "AssistantBubble")
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Minimum)

        pad_v = 8 if appearance.bubble_compact else 11
        pad_h = 13 if appearance.bubble_compact else 16
        self._root_layout = QVBoxLayout(self)
        self._root_layout.setContentsMargins(pad_h, pad_v, pad_h, pad_v + 1)
        self._root_layout.setSpacing(6 if appearance.bubble_compact else 8)

        hdr_row = QHBoxLayout()
        hdr_row.setContentsMargins(0, 0, 0, 0)
        self._lbl_header = QLabel()
        self._lbl_header.setObjectName("RoleHeader")
        self._update_header_text()
        hdr_row.addWidget(self._lbl_header)
        hdr_row.addStretch()

        self._btn_copy_all = QPushButton("Kopiuj całość")
        self._btn_copy_all.setObjectName("BubbleCopyBtn")
        self._btn_copy_all.setCursor(Qt.PointingHandCursor)
        self._btn_copy_all.clicked.connect(self._copy_all)
        hdr_row.addWidget(self._btn_copy_all)
        self._root_layout.addLayout(hdr_row)

        if msg.images:
            img_row = QHBoxLayout()
            img_row.setSpacing(8)
            for p_str in msg.images:
                img_row.addWidget(ClickableThumb(p_str))
            img_row.addStretch()
            self._root_layout.addLayout(img_row)

        if msg.files:
            names = ", ".join(Path(f).name for f in msg.files)
            files_lbl = QLabel(f"Załączone pliki: {names}")
            files_lbl.setObjectName("FileBadge")
            files_lbl.setWordWrap(True)
            self._root_layout.addWidget(files_lbl)

        self._content_layout = QVBoxLayout()
        self._content_layout.setContentsMargins(0, 0, 0, 0)
        self._content_layout.setSpacing(8)
        self._root_layout.addLayout(self._content_layout)

        self.set_text(msg.text)

    @property
    def is_user(self) -> bool:
        return self._is_user

    def set_assistant_name(self, name: str) -> None:
        self._assistant_name = (name or "Asystent").strip() or "Asystent"
        self._update_header_text()

    def _update_header_text(self) -> None:
        who = "Ty" if self._is_user else self._assistant_name
        if self._appearance.show_timestamps and self._msg.timestamp:
            self._lbl_header.setText(f"{who}  ·  {self._msg.timestamp}")
        else:
            self._lbl_header.setText(who)

    def _make_text_label(self, md_text: str) -> QLabel:
        lbl = QLabel()
        lbl.setObjectName("MessageBody")
        lbl.setWordWrap(True)
        lbl.setOpenExternalLinks(True)
        lbl.setTextInteractionFlags(Qt.TextSelectableByMouse | Qt.LinksAccessibleByMouse)
        lbl.setFocusPolicy(Qt.NoFocus)
        lbl.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Minimum)
        if self._is_user:
            lbl.setTextFormat(Qt.PlainText)
            lbl.setText(md_text)
        else:
            lbl.setTextFormat(Qt.RichText)
            lbl.setText(markdown_to_html(md_text, get_palette(self._appearance)))
        return lbl

    def _clear_block_widgets_from(self, index: int) -> None:
        while len(self._block_widgets) > index:
            w = self._block_widgets.pop()
            self._content_layout.removeWidget(w)
            w.hide()
            w.deleteLater()
        self._rendered_blocks = self._rendered_blocks[:index]

    def set_text(self, text: str) -> None:
        self._raw_text = text
        self._msg.text = text

        if self._is_user:
            blocks = [ContentBlock(kind="text", text=text)]
        else:
            blocks = parse_blocks(text)

        palette = get_palette(self._appearance)
        common = min(len(self._rendered_blocks), len(blocks))

        mismatch_idx: int | None = None
        for i in range(common):
            old_b = self._rendered_blocks[i]
            new_b = blocks[i]
            if old_b == new_b:
                continue
            if old_b.kind != new_b.kind:
                mismatch_idx = i
                break
            widget = self._block_widgets[i]
            if new_b.kind == "code" and isinstance(widget, CodeBlockWidget):
                widget.set_code(new_b.text, new_b.lang, new_b.closed)
                self._rendered_blocks[i] = new_b
            elif new_b.kind == "text" and isinstance(widget, QLabel):
                if self._is_user:
                    widget.setText(new_b.text)
                else:
                    widget.setText(markdown_to_html(new_b.text, palette))
                self._rendered_blocks[i] = new_b

        needs_swap = mismatch_idx is not None or len(blocks) < len(self._rendered_blocks)
        if needs_swap:
            self.setUpdatesEnabled(False)
        try:
            if mismatch_idx is not None:
                self._clear_block_widgets_from(mismatch_idx)
            elif len(blocks) < len(self._rendered_blocks):
                self._clear_block_widgets_from(len(blocks))

            for i in range(len(self._rendered_blocks), len(blocks)):
                b = blocks[i]
                if b.kind == "code":
                    w: QWidget = CodeBlockWidget(b.text, b.lang, self._appearance, closed=b.closed)
                else:
                    w = self._make_text_label(b.text)
                self._block_widgets.append(w)
                self._rendered_blocks.append(b)
                self._content_layout.addWidget(w)
        finally:
            if needs_swap:
                self.setUpdatesEnabled(True)

    def apply_appearance(self, appearance: AppearanceSettings) -> None:
        self._appearance = appearance
        pad_v = 8 if appearance.bubble_compact else 11
        pad_h = 13 if appearance.bubble_compact else 16
        self._root_layout.setContentsMargins(pad_h, pad_v, pad_h, pad_v + 1)
        self._root_layout.setSpacing(6 if appearance.bubble_compact else 8)
        self._update_header_text()

        palette = get_palette(appearance)
        for blk, widget in zip(self._rendered_blocks, self._block_widgets):
            if blk.kind == "code" and isinstance(widget, CodeBlockWidget):
                widget.apply_appearance(appearance)
            elif blk.kind == "text" and isinstance(widget, QLabel):
                if not self._is_user:
                    widget.setText(markdown_to_html(blk.text, palette))

    def refresh_code_heights(self) -> None:
        for w in self._block_widgets:
            if isinstance(w, CodeBlockWidget):
                w.update_height()

    def _copy_all(self) -> None:
        QApplication.clipboard().setText(self._raw_text)
        self._btn_copy_all.setText("Skopiowano ✓")
        self._copy_timer.start(1400)


class ChatViewport(QScrollArea):
    def __init__(
        self,
        appearance: AppearanceSettings,
        parent: QWidget | None = None,
        assistant_name: str = "Asystent",
    ) -> None:
        super().__init__(parent)
        self._appearance = appearance
        self._assistant_name = (assistant_name or "Asystent").strip() or "Asystent"

        self._stick_to_bottom = bool(appearance.auto_scroll)
        self._force_scroll_once = False
        self._auto_scrolling = False

        self._scroll_timer = QTimer(self)
        self._scroll_timer.setSingleShot(True)
        self._scroll_timer.timeout.connect(self._scroll_to_max)

        self.setObjectName("ChatScroll")
        self.setWidgetResizable(True)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)

        sb = self.verticalScrollBar()
        sb.rangeChanged.connect(self._on_scroll_range_changed)
        sb.actionTriggered.connect(self._on_scroll_action)
        sb.sliderMoved.connect(self._on_slider_moved)

        self._container = QWidget()
        self._container.setObjectName("ChatContainer")
        self._container.setAttribute(Qt.WA_StyledBackground, True)

        self._outer_layout = QHBoxLayout(self._container)
        self._outer_layout.setContentsMargins(16, 16, 16, 18)
        self._outer_layout.setSpacing(0)

        self._column = QWidget()
        self._column.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Preferred)
        self._column_layout = QVBoxLayout(self._column)
        self._column_layout.setAlignment(Qt.AlignTop)
        self._column_layout.setSpacing(10 if appearance.bubble_compact else 14)
        self._column_layout.setContentsMargins(0, 0, 0, 0)

        self._outer_layout.addStretch(1)
        self._outer_layout.addWidget(self._column, 10)
        self._outer_layout.addStretch(1)

        self.setWidget(self._container)

        self._empty_hint: QLabel | None = None
        self._bubbles: list[MessageBubble] = []
        self._active_bubble: MessageBubble | None = None
        self._active_text = ""

        self._apply_column_width()
        self.show_empty_state()

    def _set_scroll_value(self, value: int) -> None:
        sb = self.verticalScrollBar()
        self._auto_scrolling = True
        try:
            sb.setValue(value)
        finally:
            self._auto_scrolling = False

    def _on_scroll_range_changed(self, _min_val: int, max_val: int) -> None:
        if self._force_scroll_once or (self._stick_to_bottom and self._appearance.auto_scroll):
            self._set_scroll_value(max_val)

    def _on_scroll_action(self, action: int) -> None:
        if self.verticalScrollBar().maximum() <= 0:
            return
        if action in (
            QAbstractSlider.SliderSingleStepSub,
            QAbstractSlider.SliderPageStepSub,
            QAbstractSlider.SliderToMinimum,
        ):
            self._stick_to_bottom = False
            self._force_scroll_once = False
        elif action == QAbstractSlider.SliderToMaximum:
            self._stick_to_bottom = bool(self._appearance.auto_scroll)
        else:
            QTimer.singleShot(0, self._sync_stick_from_position)

    def _on_slider_moved(self, value: int) -> None:
        sb = self.verticalScrollBar()
        self._force_scroll_once = False
        self._stick_to_bottom = bool(self._appearance.auto_scroll) and (sb.maximum() - value) <= 60

    def _sync_stick_from_position(self) -> None:
        if not self._auto_scrolling:
            self._stick_to_bottom = bool(self._appearance.auto_scroll) and self._is_near_bottom()

    def wheelEvent(self, event) -> None:
        dy = event.pixelDelta().y()
        if dy == 0:
            dy = event.angleDelta().y()
        super().wheelEvent(event)
        if dy > 0 and self.verticalScrollBar().maximum() > 0:
            self._stick_to_bottom = False
            self._force_scroll_once = False
        elif dy < 0:
            self._stick_to_bottom = bool(self._appearance.auto_scroll) and self._is_near_bottom()

    def set_assistant_name(self, name: str, update_existing: bool = True) -> None:
        self._assistant_name = (name or "Asystent").strip() or "Asystent"
        if update_existing:
            for b in self._bubbles:
                if not b.is_user:
                    b.set_assistant_name(self._assistant_name)
        elif self._active_bubble is not None:
            self._active_bubble.set_assistant_name(self._assistant_name)

    def _apply_bubble_width(self, b: MessageBubble) -> None:
        avail = max(320, self.viewport().width() - 36)
        max_w = self._appearance.chat_max_width
        if b.is_user:
            user_max = int(min(avail, max_w if max_w > 0 else avail) * 0.84)
            b.setMaximumWidth(max(240, user_max))
        else:
            b.setMaximumWidth(16_777_215)
        b.refresh_code_heights()

    def _apply_column_width(self) -> None:
        max_w = self._appearance.chat_max_width
        if max_w and max_w > 0:
            self._column.setMaximumWidth(max_w)
        else:
            self._column.setMaximumWidth(16_777_215)

        for b in self._bubbles:
            self._apply_bubble_width(b)

    def apply_appearance(self, appearance: AppearanceSettings) -> None:
        self._appearance = appearance
        self._column_layout.setSpacing(10 if appearance.bubble_compact else 14)
        for b in self._bubbles:
            b.apply_appearance(appearance)
        self._apply_column_width()
        self._stick_to_bottom = bool(appearance.auto_scroll) and self._is_near_bottom()

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        pad = 12 if self.viewport().width() < 640 else 24
        self._outer_layout.setContentsMargins(pad, 16, pad, 18)
        self._apply_column_width()

    def clear_messages(self) -> None:
        self._scroll_timer.stop()
        self._force_scroll_once = False
        self._stick_to_bottom = bool(self._appearance.auto_scroll)
        while self._column_layout.count():
            item = self._column_layout.takeAt(0)
            w = item.widget()
            if w is not None:
                w.deleteLater()
            elif item.layout() is not None:
                sub = item.layout()
                while sub.count():
                    child = sub.takeAt(0)
                    if child.widget() is not None:
                        child.widget().deleteLater()
                sub.deleteLater()
        self._bubbles.clear()
        self._empty_hint = None
        self._active_bubble = None
        self._active_text = ""

    def show_empty_state(self) -> None:
        self.clear_messages()
        lbl = QLabel("Cześć! Napisz wiadomość, poproś o kod albo przeciągnij zdjęcia.")
        lbl.setObjectName("EmptyHint")
        lbl.setWordWrap(True)
        lbl.setAlignment(Qt.AlignCenter)
        lbl.setContentsMargins(20, 120, 20, 20)
        self._empty_hint = lbl
        self._column_layout.addWidget(lbl)

    def _hide_empty_state(self) -> None:
        if self._empty_hint is not None:
            self._column_layout.removeWidget(self._empty_hint)
            self._empty_hint.deleteLater()
            self._empty_hint = None

    def _is_near_bottom(self) -> bool:
        sb = self.verticalScrollBar()
        return (sb.maximum() - sb.value()) <= 60

    def add_message(self, msg: ChatMessage, scroll_once: bool = True) -> MessageBubble:
        self._hide_empty_state()
        bubble = MessageBubble(
            msg,
            self._appearance,
            self._column,
            assistant_name=self._assistant_name,
        )
        self._bubbles.append(bubble)

        row = QHBoxLayout()
        row.setContentsMargins(0, 0, 0, 0)
        if msg.role == "user":
            row.addStretch(1)
            row.addWidget(bubble, 5)
        else:
            row.addWidget(bubble, 1)
        self._column_layout.addLayout(row)

        self._apply_bubble_width(bubble)
        if msg.role == "user":
            self._stick_to_bottom = bool(self._appearance.auto_scroll)
            self._scroll_bottom(force=True)
        elif scroll_once:
            self._scroll_bottom(force=True)
        return bubble

    def begin_assistant_stream(self) -> None:
        msg = ChatMessage(role="assistant", text="…")
        self._active_text = ""
        self._active_bubble = self.add_message(msg, scroll_once=True)

    def set_assistant_text(self, text: str) -> None:
        if self._active_bubble is None:
            self.begin_assistant_stream()
        self._active_text = text
        self._active_bubble.set_text(text)
        if self._stick_to_bottom and self._appearance.auto_scroll:
            self._scroll_bottom(force=False)

    def append_assistant_chunk(self, chunk: str) -> None:
        if self._active_bubble is None:
            self.begin_assistant_stream()
        self._active_text += chunk
        self._active_bubble.set_text(self._active_text.lstrip())
        if self._stick_to_bottom and self._appearance.auto_scroll:
            self._scroll_bottom(force=False)

    def finish_assistant_stream(self, fallback_if_empty: str = "") -> str:
        final = self._active_text.strip() or fallback_if_empty
        if self._active_bubble is not None:
            self._active_bubble.set_text(final)
            self._active_bubble.refresh_code_heights()
        self._active_bubble = None
        self._active_text = ""
        if self._stick_to_bottom and self._appearance.auto_scroll:
            self._scroll_bottom(force=False)
        return final

    def _scroll_to_max(self) -> None:
        if self._force_scroll_once or (self._stick_to_bottom and self._appearance.auto_scroll):
            self._force_scroll_once = False
            self._set_scroll_value(self.verticalScrollBar().maximum())

    def _scroll_bottom(self, force: bool = False) -> None:
        if force:
            self._force_scroll_once = True
        elif not (self._stick_to_bottom and self._appearance.auto_scroll):
            return
        self._scroll_timer.start(0)


class AttachmentChip(QFrame):
    removed = pyqtSignal(str, object)

    def __init__(self, kind: str, path: Path, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("AttachmentChip")
        lay = QHBoxLayout(self)
        lay.setContentsMargins(9, 3, 5, 3)
        lay.setSpacing(6)

        prefix = "IMG" if kind == "img" else "PLIK"
        lbl = QLabel(f"{prefix}: {path.name}")
        lbl.setObjectName("ChipLabel")
        lbl.setToolTip(str(path))
        btn = QPushButton("×")
        btn.setObjectName("ChipRemoveBtn")
        btn.setCursor(Qt.PointingHandCursor)
        btn.clicked.connect(lambda: self.removed.emit(kind, path))

        lay.addWidget(lbl)
        lay.addWidget(btn)


class ComposerBox(QFrame):
    send_requested = pyqtSignal(str, list, list)
    cancel_requested = pyqtSignal()

    def __init__(
        self,
        image_exts: list[str] | set[str] | None = None,
        text_exts: list[str] | set[str] | None = None,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.setObjectName("ComposerBox")
        self.setAcceptDrops(True)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Maximum)
        self._image_exts: set[str] = set()
        self._text_exts: set[str] = set()
        self.set_supported_exts(
            image_exts if image_exts is not None else SUPPORTED_IMAGE_EXTS,
            text_exts if text_exts is not None else SUPPORTED_TEXT_EXTS,
        )
        self._images: list[Path] = []
        self._files: list[Path] = []

        layout = QVBoxLayout(self)
        layout.setContentsMargins(14, 10, 14, 10)
        layout.setSpacing(8)

        self.chip_scroll = QScrollArea()
        self.chip_scroll.setObjectName("ChipScroll")
        self.chip_scroll.setWidgetResizable(True)
        self.chip_scroll.setVerticalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.chip_scroll.setFixedHeight(38)
        self.chip_scroll.hide()

        self.chip_container = QWidget()
        self.chip_container.setObjectName("ChipContainer")
        self.chip_container.setAttribute(Qt.WA_StyledBackground, True)
        self.chips_layout = QHBoxLayout(self.chip_container)
        self.chips_layout.setContentsMargins(0, 0, 0, 0)
        self.chips_layout.setSpacing(6)
        self.chips_layout.addStretch()
        self.chip_scroll.setWidget(self.chip_container)
        layout.addWidget(self.chip_scroll)

        self.input_edit = QTextEdit()
        self.input_edit.setObjectName("PromptInput")
        self.input_edit.setAcceptDrops(False)
        self.set_assistant_name("")
        self.input_edit.setMinimumHeight(52)
        self.input_edit.setMaximumHeight(180)
        self.input_edit.setFixedHeight(62)
        self.input_edit.textChanged.connect(self._auto_resize_input)
        self.input_edit.installEventFilter(self)
        layout.addWidget(self.input_edit)

        bottom = QHBoxLayout()
        bottom.setSpacing(8)
        self.btn_img = QPushButton("+ Zdjęcie")
        self.btn_img.setObjectName("GhostBtn")
        self.btn_file = QPushButton("+ Plik")
        self.btn_file.setObjectName("GhostBtn")
        self.btn_send = QPushButton("Wyślij")
        self.btn_send.setObjectName("PrimaryBtn")
        self.btn_stop = QPushButton("Stop")
        self.btn_stop.setObjectName("StopBtn")
        self.btn_stop.hide()

        for b in (self.btn_img, self.btn_file, self.btn_send, self.btn_stop):
            b.setCursor(Qt.PointingHandCursor)

        self.btn_img.clicked.connect(self._pick_images)
        self.btn_file.clicked.connect(self._pick_files)
        self.btn_send.clicked.connect(self._emit_send)
        self.btn_stop.clicked.connect(self.cancel_requested.emit)

        bottom.addWidget(self.btn_img)
        bottom.addWidget(self.btn_file)
        bottom.addStretch()
        bottom.addWidget(self.btn_stop)
        bottom.addWidget(self.btn_send)
        layout.addLayout(bottom)

    def set_assistant_name(self, name: str) -> None:
        clean = (name or "").strip()
        if clean:
            self.input_edit.setPlaceholderText(
                f"Zapytaj ({clean})… (Enter = wyślij, Shift+Enter = nowa linia, przeciągnij zdjęcia lub pliki)"
            )
        else:
            self.input_edit.setPlaceholderText(
                "Napisz wiadomość… (Enter = wyślij, Shift+Enter = nowa linia, przeciągnij zdjęcia lub pliki)"
            )

    def _auto_resize_input(self) -> None:
        doc_h = int(self.input_edit.document().size().height()) + 14
        target = max(56, min(180, doc_h))
        if self.input_edit.height() != target:
            self.input_edit.setFixedHeight(target)

    def set_running(self, running: bool) -> None:
        self.btn_send.setVisible(not running)
        self.btn_stop.setVisible(running)
        self.btn_img.setEnabled(not running)
        self.btn_file.setEnabled(not running)
        self.input_edit.setReadOnly(running)

    def clear_attachments(self) -> None:
        self._images.clear()
        self._files.clear()
        self._refresh_chips()

    def set_supported_exts(
        self,
        image_exts: list[str] | set[str],
        text_exts: list[str] | set[str],
    ) -> None:
        self._image_exts = {
            (e if e.startswith(".") else f".{e}").lower()
            for e in image_exts
            if str(e).strip()
        }
        self._text_exts = {
            (e if e.startswith(".") else f".{e}").lower()
            for e in text_exts
            if str(e).strip()
        }

    def add_paths(self, paths: list[Path]) -> None:
        for raw in paths:
            try:
                p = raw.resolve()
            except OSError:
                continue
            if not p.is_file():
                continue
            if p.suffix.lower() in self._image_exts:
                if p not in self._images:
                    self._images.append(p)
            else:
                if p not in self._files:
                    self._files.append(p)
        self._refresh_chips()

    def _pick_images(self) -> None:
        patterns = " ".join(f"*{ext}" for ext in sorted(self._image_exts)) or "*.*"
        files, _ = QFileDialog.getOpenFileNames(
            self,
            "Wybierz zdjęcia",
            "",
            f"Obrazy ({patterns});;Wszystkie pliki (*.*)",
        )
        if files:
            self.add_paths([Path(f) for f in files])

    def _pick_files(self) -> None:
        patterns = " ".join(f"*{ext}" for ext in sorted(self._text_exts))
        flt = (
            f"Wszystkie pliki (*.*);;Dokumenty z ustawień ({patterns})"
            if patterns
            else "Wszystkie pliki (*.*)"
        )
        files, _ = QFileDialog.getOpenFileNames(self, "Wybierz pliki", "", flt)
        if files:
            self.add_paths([Path(f) for f in files])

    def _remove_attachment(self, kind: str, path: Path) -> None:
        if kind == "img" and path in self._images:
            self._images.remove(path)
        elif kind == "file" and path in self._files:
            self._files.remove(path)
        self._refresh_chips()

    def _refresh_chips(self) -> None:
        while self.chips_layout.count():
            item = self.chips_layout.takeAt(0)
            if item.widget() is not None:
                item.widget().deleteLater()

        has_any = bool(self._images or self._files)
        for p in self._images:
            chip = AttachmentChip("img", p)
            chip.removed.connect(self._remove_attachment)
            self.chips_layout.addWidget(chip)
        for p in self._files:
            chip = AttachmentChip("file", p)
            chip.removed.connect(self._remove_attachment)
            self.chips_layout.addWidget(chip)
        self.chips_layout.addStretch()
        self.chip_scroll.setVisible(has_any)

    def _emit_send(self) -> None:
        prompt = self.input_edit.toPlainText().strip()
        if not prompt and not self._images and not self._files:
            return
        imgs = list(self._images)
        files = list(self._files)
        self.input_edit.clear()
        self.clear_attachments()
        fallback = "Opisz załączony obraz." if imgs else "Przeanalizuj załączony plik."
        self.send_requested.emit(prompt or fallback, imgs, files)

    def eventFilter(self, obj, event) -> bool:
        if obj is self.input_edit and event.type() == QEvent.KeyPress:
            if event.key() in (Qt.Key_Return, Qt.Key_Enter) and not (event.modifiers() & Qt.ShiftModifier):
                if self.btn_send.isVisible():
                    self._emit_send()
                return True
        return super().eventFilter(obj, event)

    def dragEnterEvent(self, event) -> None:
        if event.mimeData().hasUrls():
            event.acceptProposedAction()

    def dropEvent(self, event) -> None:
        paths = [Path(u.toLocalFile()) for u in event.mimeData().urls() if u.isLocalFile()]
        if paths:
            self.add_paths(paths)


class _ConversationDelegate(QStyledItemDelegate):
    more_clicked = pyqtSignal(int, object)

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.hover_row: int = -1
        self.hover_on_more: bool = False
        self._btn_size = 26
        self._margin = 6
        self._row_height = 40

        self.bg_selected = QColor("#1e3a5f")
        self.border_selected = QColor("#60a5fa")
        self.bg_hover = QColor("#2c303a")
        self.fg_selected = QColor("#eef2f6")
        self.fg_normal = QColor("#cbd5e1")
        self.btn_bg_normal = QColor("#26282f")
        self.btn_bg_hover = QColor("#515868")
        self.dots_color = QColor("#eef2f6")

    def apply_palette(self, palette: dict, compact: bool = False) -> None:
        self.bg_selected = QColor(palette["accent_soft"])
        self.border_selected = QColor(palette["accent_border"])
        self.bg_hover = QColor(palette["hover"])
        self.fg_selected = QColor(palette["fg_primary"])
        self.fg_normal = QColor(palette["fg_secondary"])
        self.btn_bg_normal = QColor(palette["bg_surface_alt"])
        self.btn_bg_hover = QColor(palette["scroll_hover"])
        self.dots_color = QColor(palette["fg_primary"])
        self._row_height = 36 if compact else 42

    def _row_rect(self, option_rect: QRect) -> QRect:
        return option_rect.adjusted(2, 3, -2, -3)

    def _more_rect(self, row_rect: QRect) -> QRect:
        return QRect(
            row_rect.right() - self._margin - self._btn_size,
            row_rect.center().y() - self._btn_size // 2,
            self._btn_size,
            self._btn_size,
        )

    def sizeHint(self, option, index) -> QSize:
        s = super().sizeHint(option, index)
        return QSize(s.width(), max(self._row_height, s.height()))

    def paint(self, painter: QPainter, option, index) -> None:
        painter.save()
        painter.setRenderHint(QPainter.Antialiasing, True)

        row_rect = self._row_rect(option.rect)
        pill_radius = row_rect.height() / 2.0

        is_selected = bool(option.state & QStyle.State_Selected)
        is_hover = index.row() == self.hover_row

        if is_selected:
            painter.setPen(QPen(self.border_selected, 1))
            painter.setBrush(self.bg_selected)
            painter.drawRoundedRect(row_rect.adjusted(0, 0, -1, -1), pill_radius, pill_radius)
        elif is_hover:
            painter.setPen(Qt.NoPen)
            painter.setBrush(self.bg_hover)
            painter.drawRoundedRect(row_rect, pill_radius, pill_radius)

        show_more = is_hover or is_selected
        btn_rect = self._more_rect(row_rect)

        text_left = row_rect.left() + 14
        text_right = (btn_rect.left() - 6) if show_more else (row_rect.right() - 14)
        text_rect = QRect(
            text_left,
            row_rect.top(),
            max(20, text_right - text_left),
            row_rect.height(),
        )

        title = str(index.data(Qt.DisplayRole) or "")
        painter.setPen(self.fg_selected if is_selected else self.fg_normal)
        font = QFont(option.font)
        if is_selected:
            font.setBold(True)
        painter.setFont(font)
        elided = painter.fontMetrics().elidedText(title, Qt.ElideRight, text_rect.width())
        painter.drawText(text_rect, Qt.AlignVCenter | Qt.AlignLeft, elided)

        if show_more:
            over_btn = False
            if is_hover:
                parent_view = self.parent()
                if parent_view is not None:
                    local_pos = parent_view.viewport().mapFromGlobal(QCursor.pos())
                    over_btn = btn_rect.contains(local_pos)

            painter.setPen(Qt.NoPen)
            painter.setBrush(self.btn_bg_hover if over_btn else self.btn_bg_normal)
            btn_radius = btn_rect.height() / 2.0
            painter.drawRoundedRect(btn_rect, btn_radius, btn_radius)

            painter.setBrush(self.dots_color)
            cx = btn_rect.center().x()
            cy = btn_rect.center().y()
            for dx in (-5, 0, 5):
                painter.drawEllipse(cx + dx - 1, cy - 1, 3, 3)

        painter.restore()

    def editorEvent(self, event, model, option, index):
        if event.type() == QEvent.MouseButtonRelease and event.button() == Qt.LeftButton:
            row_rect = self._row_rect(option.rect)
            if self._more_rect(row_rect).contains(event.pos()):
                self.more_clicked.emit(index.row(), event.globalPos())
                return True
        return super().editorEvent(event, model, option, index)


class ConversationListWidget(QListWidget):
    rename_requested = pyqtSignal(str)
    delete_requested = pyqtSignal(str)

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.setMouseTracking(True)
        self.viewport().setMouseTracking(True)
        self._delegate = _ConversationDelegate(self)
        self.setItemDelegate(self._delegate)
        self._delegate.more_clicked.connect(self._open_menu_for_row)
        self._palette: dict | None = None
        self._ui_font_family: str | None = None
        self._ui_font_size: int | None = None

    def apply_theme(self, appearance: AppearanceSettings) -> None:
        palette = get_palette(appearance)
        self._palette = palette
        self._ui_font_family = appearance.ui_font_family
        self._ui_font_size = max(10, int(appearance.ui_font_size))
        self._delegate.apply_palette(palette, compact=appearance.bubble_compact)
        self.viewport().update()

    def _build_context_menu_qss(self) -> str:
        p = self._palette or {
            "bg_surface": "#1e2028",
            "border": "#2d313c",
            "border_strong": "#3a3f4b",
            "hover": "#2c303a",
            "fg_primary": "#eef2f6",
            "fg_muted": "#94a3b8",
        }
        return f"""
            QMenu#ConvContextMenu {{
                background-color: {p['bg_surface']};
                color: {p['fg_primary']};
                border: 1px solid {p['border_strong']};
                border-radius: 10px;
                padding: 5px;
            }}
            QMenu#ConvContextMenu::item {{
                background-color: transparent;
                color: {p['fg_primary']};
                padding: 7px 18px 7px 14px;
                margin: 1px 0px;
                border-radius: 6px;
                min-width: 132px;
            }}
            QMenu#ConvContextMenu::item:selected {{
                background-color: {p['hover']};
                color: {p['fg_primary']};
            }}
            QMenu#ConvContextMenu::item:disabled {{
                color: {p['fg_muted']};
            }}
            QMenu#ConvContextMenu::separator {{
                height: 1px;
                background-color: {p['border']};
                margin: 4px 8px;
            }}
        """

    def mouseMoveEvent(self, event) -> None:
        idx = self.indexAt(event.pos())
        row = idx.row()
        on_more = False
        if row >= 0:
            row_rect = self._delegate._row_rect(self.visualRect(idx))
            on_more = self._delegate._more_rect(row_rect).contains(event.pos())
        if row != self._delegate.hover_row or on_more != self._delegate.hover_on_more:
            self._delegate.hover_row = row
            self._delegate.hover_on_more = on_more
            self.viewport().update()
        super().mouseMoveEvent(event)

    def leaveEvent(self, event) -> None:
        if self._delegate.hover_row != -1 or self._delegate.hover_on_more:
            self._delegate.hover_row = -1
            self._delegate.hover_on_more = False
            self.viewport().update()
        super().leaveEvent(event)

    def contextMenuEvent(self, event) -> None:
        row = self.indexAt(event.pos()).row()
        if row >= 0:
            self._open_menu_for_row(row, event.globalPos())

    def _open_menu_for_row(self, row: int, global_pos) -> None:
        item = self.item(row)
        if not item:
            return
        conv_id = item.data(Qt.UserRole)
        if not conv_id:
            return

        menu = QMenu(self)
        menu.setObjectName("ConvContextMenu")
        menu.setWindowFlags(
            menu.windowFlags() | Qt.FramelessWindowHint | Qt.NoDropShadowWindowHint
        )
        menu.setAttribute(Qt.WA_TranslucentBackground, True)
        if self._ui_font_family and self._ui_font_size:
            mf = QFont(self._ui_font_family)
            mf.setPixelSize(self._ui_font_size)
            menu.setFont(mf)
        menu.setStyleSheet(self._build_context_menu_qss())

        act_rename = QAction("Zmień nazwę", menu)
        act_delete = QAction("Usuń", menu)
        menu.addAction(act_rename)
        menu.addSeparator()
        menu.addAction(act_delete)

        chosen = menu.exec_(global_pos)
        if chosen == act_rename:
            self.rename_requested.emit(str(conv_id))
        elif chosen == act_delete:
            self.delete_requested.emit(str(conv_id))


class _WinCtrlButton(QPushButton):
    def __init__(self, kind: str, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._kind = kind
        self._icon_color = QColor("#cbd5e1")
        self._hover_icon_color = QColor("#eef2f6")
        self._hovered = False
        self.setFixedSize(46, 36)
        self.setFocusPolicy(Qt.NoFocus)
        self.setCursor(Qt.PointingHandCursor)
        self.setObjectName("WinCloseBtn" if kind == "close" else "WinCtrlBtn")

    def set_kind(self, kind: str) -> None:
        self._kind = kind
        self.update()

    def set_icon_colors(self, normal: str, hover: str) -> None:
        self._icon_color = QColor(normal)
        self._hover_icon_color = QColor(hover)
        self.update()

    def enterEvent(self, event) -> None:
        self._hovered = True
        self.update()
        super().enterEvent(event)

    def leaveEvent(self, event) -> None:
        self._hovered = False
        self.update()
        super().leaveEvent(event)

    def paintEvent(self, event) -> None:
        super().paintEvent(event)
        painter = QPainter(self)
        color = self._hover_icon_color if self._hovered else self._icon_color
        pen = QPen(color, 1.2)
        pen.setCapStyle(Qt.FlatCap)
        painter.setPen(pen)
        painter.setBrush(Qt.NoBrush)

        cx = self.width() // 2
        cy = self.height() // 2

        if self._kind == "min":
            painter.drawLine(cx - 5, cy, cx + 5, cy)
        elif self._kind == "max":
            painter.drawRect(cx - 5, cy - 5, 10, 10)
        elif self._kind == "restore":
            painter.drawLine(cx - 3, cy - 5, cx + 5, cy - 5)
            painter.drawLine(cx + 5, cy - 5, cx + 5, cy + 3)
            painter.drawLine(cx - 3, cy - 5, cx - 3, cy - 3)
            painter.drawLine(cx + 3, cy + 3, cx + 5, cy + 3)
            painter.drawRect(cx - 5, cy - 3, 8, 8)
        elif self._kind == "close":
            painter.setRenderHint(QPainter.Antialiasing, True)
            painter.drawLine(cx - 5, cy - 5, cx + 5, cy + 5)
            painter.drawLine(cx + 5, cy - 5, cx - 5, cy + 5)
        painter.end()


class CustomTitleBar(QFrame):
    minimize_clicked = pyqtSignal()
    maximize_toggled = pyqtSignal()
    close_clicked = pyqtSignal()

    def __init__(self, title: str = "LLM Desktop Launcher", parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("CustomTitleBar")
        self.setFixedHeight(36)
        self._press_pos: QPoint | None = None
        self._drag_offset: QPoint | None = None

        lay = QHBoxLayout(self)
        lay.setContentsMargins(14, 0, 0, 0)
        lay.setSpacing(0)

        self.lbl_icon = QLabel(self)
        self.lbl_icon.setObjectName("TitleBarIcon")
        self.lbl_icon.setFixedSize(18, 18)
        self.lbl_icon.setAlignment(Qt.AlignCenter)
        self.lbl_icon.setStyleSheet(
            "padding: 0px; margin: 0px; border: none; background: transparent;"
        )
        self.lbl_icon.setAttribute(Qt.WA_TransparentForMouseEvents, True)
        self.lbl_icon.hide()
        lay.addWidget(self.lbl_icon)

        self._icon_spacer = QWidget(self)
        self._icon_spacer.setFixedSize(8, 1)
        self._icon_spacer.setAttribute(Qt.WA_TransparentForMouseEvents, True)
        self._icon_spacer.hide()
        lay.addWidget(self._icon_spacer)

        self.lbl_title = QLabel(title)
        self.lbl_title.setObjectName("TitleBarText")
        self.lbl_title.setAttribute(Qt.WA_TransparentForMouseEvents, True)
        lay.addWidget(self.lbl_title)
        lay.addStretch(1)

        self.btn_min = _WinCtrlButton("min", self)
        self.btn_min.setToolTip("Minimalizuj")
        self.btn_max = _WinCtrlButton("max", self)
        self.btn_max.setToolTip("Maksymalizuj")
        self.btn_close = _WinCtrlButton("close", self)
        self.btn_close.setToolTip("Zamknij")

        self.btn_min.clicked.connect(self.minimize_clicked.emit)
        self.btn_max.clicked.connect(self.maximize_toggled.emit)
        self.btn_close.clicked.connect(self.close_clicked.emit)

        lay.addWidget(self.btn_min)
        lay.addWidget(self.btn_max)
        lay.addWidget(self.btn_close)

    def set_icon(self, icon: QIcon) -> None:
        if icon.isNull():
            self.lbl_icon.hide()
            self._icon_spacer.hide()
            return
        pm = icon.pixmap(QSize(18, 18))
        if pm.isNull():
            self.lbl_icon.hide()
            self._icon_spacer.hide()
            return
        self.lbl_icon.setPixmap(pm)
        self.lbl_icon.show()
        self._icon_spacer.show()

    def set_title(self, title: str) -> None:
        self.lbl_title.setText(title)

    def set_maximized(self, is_max: bool) -> None:
        self.btn_max.set_kind("restore" if is_max else "max")
        self.btn_max.setToolTip("Przywróć" if is_max else "Maksymalizuj")

    def apply_theme(self, appearance: AppearanceSettings) -> None:
        p = get_palette(appearance)
        self.btn_min.set_icon_colors(p["fg_secondary"], p["fg_primary"])
        self.btn_max.set_icon_colors(p["fg_secondary"], p["fg_primary"])
        self.btn_close.set_icon_colors(p["fg_secondary"], "#ffffff")

    def mousePressEvent(self, event) -> None:
        if event.button() == Qt.LeftButton:
            self._press_pos = event.globalPos()
            self._drag_offset = event.globalPos() - self.window().frameGeometry().topLeft()
            event.accept()
            return
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event) -> None:
        if (event.buttons() & Qt.LeftButton) and self._press_pos is not None:
            if (event.globalPos() - self._press_pos).manhattanLength() >= QApplication.startDragDistance():
                win = self.window()
                self._press_pos = None
                if win.isMaximized():
                    ratio_x = event.pos().x() / max(1, self.width())
                    win.showNormal()
                    self._drag_offset = QPoint(int(win.width() * ratio_x), self.height() // 2)
                    win.move(event.globalPos() - self._drag_offset)
                handle = win.windowHandle()
                if handle is not None and hasattr(handle, "startSystemMove"):
                    if handle.startSystemMove():
                        self._drag_offset = None
                        event.accept()
                        return
            else:
                return

        if (event.buttons() & Qt.LeftButton) and self._drag_offset is not None:
            self.window().move(event.globalPos() - self._drag_offset)
            event.accept()
            return
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event) -> None:
        self._press_pos = None
        self._drag_offset = None
        super().mouseReleaseEvent(event)

    def mouseDoubleClickEvent(self, event) -> None:
        if event.button() == Qt.LeftButton:
            self._press_pos = None
            self._drag_offset = None
            self.maximize_toggled.emit()
            event.accept()
            return
        super().mouseDoubleClickEvent(event)

class ConfirmDialog(QDialog):
    def __init__(
        self,
        title: str,
        message: str = "",
        confirm_text: str = "Usuń",
        cancel_text: str = "Anuluj",
        note: str = "",
        danger: bool = True,
        appearance: AppearanceSettings | None = None,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.setWindowTitle(title)
        self.setModal(True)
        self.setWindowFlags(Qt.Dialog | Qt.FramelessWindowHint)
        self.setAttribute(Qt.WA_TranslucentBackground, True)
        self._drag_offset: QPoint | None = None

        if appearance is not None:
            p = get_palette(appearance)
            font_family = appearance.ui_font_family
            font_size = max(10, int(appearance.ui_font_size))
        else:
            p = {
                "bg_surface": "#1e2028",
                "bg_surface_alt": "#26282f",
                "border_strong": "#3a3f4b",
                "hover": "#2c303a",
                "fg_primary": "#eef2f6",
                "fg_secondary": "#cbd5e1",
                "fg_muted": "#94a3b8",
                "accent": "#3b82f6",
                "accent_border": "#60a5fa",
            }
            font_family = self.font().family()
            font_size = 13

        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)

        card = QFrame(self)
        card.setObjectName("ConfirmCard")
        card.setMinimumWidth(340)
        card.setMaximumWidth(440)
        outer.addWidget(card)

        lay = QVBoxLayout(card)
        lay.setContentsMargins(22, 20, 22, 18)
        lay.setSpacing(10)

        lbl_title = QLabel(title, card)
        lbl_title.setObjectName("ConfirmTitle")
        title_font = QFont(font_family)
        title_font.setPixelSize(font_size + 3)
        title_font.setBold(True)
        lbl_title.setFont(title_font)
        lbl_title.setWordWrap(True)
        lay.addWidget(lbl_title)

        lbl_msg = QLabel(message, card)
        lbl_msg.setObjectName("ConfirmMessage")
        body_font = QFont(font_family)
        body_font.setPixelSize(font_size)
        lbl_msg.setFont(body_font)
        lbl_msg.setWordWrap(True)
        lay.addWidget(lbl_msg)

        if note:
            lbl_note = QLabel(note, card)
            lbl_note.setObjectName("ConfirmNote")
            note_font = QFont(font_family)
            note_font.setPixelSize(max(10, font_size - 1))
            lbl_note.setFont(note_font)
            lbl_note.setWordWrap(True)
            lay.addWidget(lbl_note)

        lay.addSpacing(8)

        btn_row = QHBoxLayout()
        btn_row.setContentsMargins(0, 0, 0, 0)
        btn_row.setSpacing(8)
        btn_row.addStretch(1)

        self.btn_cancel = QPushButton(cancel_text, card)
        self.btn_cancel.setObjectName("ConfirmCancelBtn")
        self.btn_cancel.setCursor(Qt.PointingHandCursor)
        self.btn_cancel.setFont(body_font)
        self.btn_cancel.setDefault(True)
        self.btn_cancel.setAutoDefault(True)
        self.btn_cancel.clicked.connect(self.reject)

        self.btn_confirm = QPushButton(confirm_text, card)
        self.btn_confirm.setObjectName("ConfirmActionBtn")
        self.btn_confirm.setCursor(Qt.PointingHandCursor)
        confirm_font = QFont(font_family)
        confirm_font.setPixelSize(font_size)
        confirm_font.setBold(True)
        self.btn_confirm.setFont(confirm_font)
        self.btn_confirm.clicked.connect(self.accept)

        btn_row.addWidget(self.btn_cancel)
        btn_row.addWidget(self.btn_confirm)
        lay.addLayout(btn_row)

        action_bg = "#dc2626" if danger else p["accent"]
        action_hover = "#ef4444" if danger else p["accent_border"]
        action_pressed = "#b91c1c" if danger else p["accent"]

        self.setStyleSheet(
            f"""
            QFrame#ConfirmCard {{
                background-color: {p['bg_surface']};
                border: 1px solid {p['border_strong']};
                border-radius: 14px;
            }}
            QLabel#ConfirmTitle {{
                color: {p['fg_primary']};
                background: transparent;
                border: none;
                padding: 0px 2px;
            }}
            QLabel#ConfirmMessage {{
                color: {p['fg_secondary']};
                background: transparent;
                border: none;
                padding: 0px 2px;
            }}
            QLabel#ConfirmNote {{
                color: {p['fg_muted']};
                background: transparent;
                border: none;
                padding: 0px 2px;
            }}
            QPushButton#ConfirmCancelBtn {{
                background-color: {p['bg_surface_alt']};
                color: {p['fg_primary']};
                border: 1px solid {p['border_strong']};
                border-radius: 8px;
                padding: 7px 16px;
                min-width: 84px;
            }}
            QPushButton#ConfirmCancelBtn:hover {{
                background-color: {p['hover']};
            }}
            QPushButton#ConfirmCancelBtn:focus {{
                border: 1px solid {p['accent_border']};
            }}
            QPushButton#ConfirmActionBtn {{
                background-color: {action_bg};
                color: #ffffff;
                border: 1px solid transparent;
                border-radius: 8px;
                padding: 7px 16px;
                min-width: 84px;
            }}
            QPushButton#ConfirmActionBtn:hover {{
                background-color: {action_hover};
            }}
            QPushButton#ConfirmActionBtn:pressed {{
                background-color: {action_pressed};
            }}
            """
        )
        self.adjustSize()
        self.btn_cancel.setFocus()

    def showEvent(self, event) -> None:
        super().showEvent(event)
        self.adjustSize()
        parent = self.parentWidget()
        if parent is not None:
            geo = self.frameGeometry()
            geo.moveCenter(parent.frameGeometry().center())
            self.move(geo.topLeft())

    def mousePressEvent(self, event) -> None:
        if event.button() == Qt.LeftButton:
            self._drag_offset = event.globalPos() - self.frameGeometry().topLeft()
            event.accept()
            return
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event) -> None:
        if (event.buttons() & Qt.LeftButton) and self._drag_offset is not None:
            self.move(event.globalPos() - self._drag_offset)
            event.accept()
            return
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event) -> None:
        self._drag_offset = None
        super().mouseReleaseEvent(event)
class TextInputDialog(QDialog):
    def __init__(
        self,
        title: str,
        label: str = "",
        initial_text: str = "",
        placeholder: str = "",
        confirm_text: str = "Zapisz",
        cancel_text: str = "Anuluj",
        require_non_empty: bool = True,
        appearance: AppearanceSettings | None = None,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.setWindowTitle(title)
        self.setModal(True)
        self.setWindowFlags(Qt.Dialog | Qt.FramelessWindowHint)
        self.setAttribute(Qt.WA_TranslucentBackground, True)
        self._drag_offset: QPoint | None = None
        self._require_non_empty = require_non_empty
        self._first_show = True

        if appearance is not None:
            p = get_palette(appearance)
            font_family = appearance.ui_font_family
            font_size = max(10, int(appearance.ui_font_size))
        else:
            p = {
                "bg_surface": "#1e2028",
                "bg_surface_alt": "#26282f",
                "bg_input": "#181a20",
                "border_strong": "#3a3f4b",
                "hover": "#2c303a",
                "fg_primary": "#eef2f6",
                "fg_secondary": "#cbd5e1",
                "fg_muted": "#94a3b8",
                "accent": "#3b82f6",
                "accent_border": "#60a5fa",
            }
            font_family = self.font().family()
            font_size = 13

        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)

        card = QFrame(self)
        card.setObjectName("InputCard")
        card.setMinimumWidth(360)
        card.setMaximumWidth(460)
        outer.addWidget(card)

        lay = QVBoxLayout(card)
        lay.setContentsMargins(22, 20, 22, 18)
        lay.setSpacing(10)

        body_font = QFont(font_family)
        body_font.setPixelSize(font_size)

        lbl_title = QLabel(title, card)
        lbl_title.setObjectName("InputTitle")
        title_font = QFont(font_family)
        title_font.setPixelSize(font_size + 3)
        title_font.setBold(True)
        lbl_title.setFont(title_font)
        lbl_title.setWordWrap(True)
        lay.addWidget(lbl_title)

        if label:
            lbl_msg = QLabel(label, card)
            lbl_msg.setObjectName("InputLabel")
            lbl_msg.setFont(body_font)
            lbl_msg.setWordWrap(True)
            lay.addWidget(lbl_msg)

        self.input_edit = QLineEdit(initial_text, card)
        self.input_edit.setObjectName("InputField")
        self.input_edit.setFont(body_font)
        if placeholder:
            self.input_edit.setPlaceholderText(placeholder)
        self.input_edit.textChanged.connect(self._sync_confirm_state)
        lay.addWidget(self.input_edit)

        lay.addSpacing(6)

        btn_row = QHBoxLayout()
        btn_row.setContentsMargins(0, 0, 0, 0)
        btn_row.setSpacing(8)
        btn_row.addStretch(1)

        self.btn_cancel = QPushButton(cancel_text, card)
        self.btn_cancel.setObjectName("InputCancelBtn")
        self.btn_cancel.setCursor(Qt.PointingHandCursor)
        self.btn_cancel.setFont(body_font)
        self.btn_cancel.setAutoDefault(False)
        self.btn_cancel.clicked.connect(self.reject)

        self.btn_confirm = QPushButton(confirm_text, card)
        self.btn_confirm.setObjectName("InputActionBtn")
        self.btn_confirm.setCursor(Qt.PointingHandCursor)
        confirm_font = QFont(font_family)
        confirm_font.setPixelSize(font_size)
        confirm_font.setBold(True)
        self.btn_confirm.setFont(confirm_font)
        self.btn_confirm.setDefault(True)
        self.btn_confirm.setAutoDefault(True)
        self.btn_confirm.clicked.connect(self._on_accept)

        btn_row.addWidget(self.btn_cancel)
        btn_row.addWidget(self.btn_confirm)
        lay.addLayout(btn_row)

        input_bg = p.get("bg_input", p["bg_surface_alt"])
        muted_fg = p.get("fg_muted", p["fg_secondary"])

        self.setStyleSheet(
            f"""
            QFrame#InputCard {{
                background-color: {p['bg_surface']};
                border: 1px solid {p['border_strong']};
                border-radius: 14px;
            }}
            QLabel#InputTitle {{
                color: {p['fg_primary']};
                background: transparent;
                border: none;
                padding: 0px 2px;
            }}
            QLabel#InputLabel {{
                color: {p['fg_secondary']};
                background: transparent;
                border: none;
                padding: 0px 2px;
            }}
            QLineEdit#InputField {{
                background-color: {input_bg};
                color: {p['fg_primary']};
                border: 1px solid {p['border_strong']};
                border-radius: 8px;
                padding: 6px 12px;
                min-height: {max(24, font_size + 8)}px;
                selection-background-color: {p['accent']};
                selection-color: #ffffff;
            }}
            QLineEdit#InputField:focus {{
                border: 1px solid {p['accent_border']};
            }}
            QPushButton#InputCancelBtn {{
                background-color: {p['bg_surface_alt']};
                color: {p['fg_primary']};
                border: 1px solid {p['border_strong']};
                border-radius: 8px;
                padding: 7px 16px;
                min-width: 84px;
            }}
            QPushButton#InputCancelBtn:hover {{
                background-color: {p['hover']};
            }}
            QPushButton#InputCancelBtn:focus {{
                border: 1px solid {p['accent_border']};
            }}
            QPushButton#InputActionBtn {{
                background-color: {p['accent']};
                color: #ffffff;
                border: 1px solid transparent;
                border-radius: 8px;
                padding: 7px 16px;
                min-width: 84px;
            }}
            QPushButton#InputActionBtn:hover {{
                background-color: {p['accent_border']};
            }}
            QPushButton#InputActionBtn:pressed {{
                background-color: {p['accent']};
            }}
            QPushButton#InputActionBtn:disabled {{
                background-color: {p['bg_surface_alt']};
                color: {muted_fg};
                border: 1px solid {p['border_strong']};
            }}
            """
        )
        self._sync_confirm_state()
        self.adjustSize()

    def value(self) -> str:
        return " ".join(self.input_edit.text().split())

    def _sync_confirm_state(self) -> None:
        if self._require_non_empty:
            self.btn_confirm.setEnabled(bool(self.value()))

    def _on_accept(self) -> None:
        if self._require_non_empty and not self.value():
            self.input_edit.setFocus()
            return
        self.accept()

    def showEvent(self, event) -> None:
        super().showEvent(event)
        self.adjustSize()
        parent = self.parentWidget()
        if parent is not None:
            geo = self.frameGeometry()
            geo.moveCenter(parent.frameGeometry().center())
            self.move(geo.topLeft())
        if self._first_show:
            self._first_show = False
            self.input_edit.setFocus()
            self.input_edit.selectAll()

    def mousePressEvent(self, event) -> None:
        if event.button() == Qt.LeftButton:
            self._drag_offset = event.globalPos() - self.frameGeometry().topLeft()
            event.accept()
            return
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event) -> None:
        if (event.buttons() & Qt.LeftButton) and self._drag_offset is not None:
            self.move(event.globalPos() - self._drag_offset)
            event.accept()
            return
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event) -> None:
        self._drag_offset = None
        super().mouseReleaseEvent(event)