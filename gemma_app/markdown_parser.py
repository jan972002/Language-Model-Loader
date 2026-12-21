import html
import re
from dataclasses import dataclass

from PyQt5.QtCore import QRegularExpression
from PyQt5.QtGui import QColor, QFont, QSyntaxHighlighter, QTextCharFormat

_FENCE_OPEN_RE = re.compile(r"^[ ]{0,3}(`{3,}|~{3,})([^\n]*)$")
_HEADING_RE = re.compile(r"^[ ]{0,3}(#{1,4})\s+(.+)$")
_HR_RE = re.compile(r"^[ ]{0,3}(?:-\s*){3,}$|^[ ]{0,3}(?:\*\s*){3,}$|^[ ]{0,3}(?:_\s*){3,}$")
_UL_RE = re.compile(r"^([ ]*)([-*+])\s+(.+)$")
_OL_RE = re.compile(r"^([ ]*)(\d+)\.\s+(.+)$")
_QUOTE_RE = re.compile(r"^[ ]{0,3}>\s?(.*)$")

_INLINE_CODE_RE = re.compile(r"`([^`\n]+)`")
_LINK_RE = re.compile(r"\[([^\]]+)\]\((https?://[^\s)]+)\)")
_BOLD_ITALIC_RE = re.compile(r"\*\*\*(.+?)\*\*\*")
_BOLD_RE = re.compile(r"\*\*(.+?)\*\*|__(.+?)__")
_ITALIC_RE = re.compile(r"(?<!\*)\*([^*\n]+?)\*(?!\*)|(?<![\w\\])_([^_\n]+?)_(?!\w)")
_STRIKE_RE = re.compile(r"~~(.+?)~~")

LANG_DISPLAY_NAMES = {
    "": "Kod / tekst",
    "text": "Tekst do skopiowania",
    "txt": "Tekst do skopiowania",
    "plain": "Tekst do skopiowania",
    "plaintext": "Tekst do skopiowania",
    "markdown": "Markdown",
    "md": "Markdown",
    "prompt": "Prompt",
    "email": "Wiadomość / e-mail",
    "py": "Python",
    "python": "Python",
    "js": "JavaScript",
    "javascript": "JavaScript",
    "ts": "TypeScript",
    "typescript": "TypeScript",
    "json": "JSON",
    "yaml": "YAML",
    "yml": "YAML",
    "bash": "Bash",
    "sh": "Shell",
    "powershell": "PowerShell",
    "ps1": "PowerShell",
    "cmd": "CMD",
    "bat": "Batch",
    "sql": "SQL",
    "html": "HTML",
    "xml": "XML",
    "css": "CSS",
    "c": "C",
    "cpp": "C++",
    "csharp": "C#",
    "cs": "C#",
    "java": "Java",
    "rust": "Rust",
    "rs": "Rust",
    "go": "Go",
}

PROSE_FENCE_LANGS = {"text", "txt", "plain", "plaintext", "markdown", "md", "prompt", "email", "list", "copy"}


@dataclass(frozen=True)
class ContentBlock:
    kind: str  # "text" | "code"
    text: str
    lang: str = ""
    closed: bool = True


def display_lang_name(lang: str) -> str:
    low = lang.strip().lower()
    if low in LANG_DISPLAY_NAMES:
        return LANG_DISPLAY_NAMES[low]
    return lang.strip() or "Kod / tekst"


def is_prose_fence(lang: str) -> bool:
    return lang.strip().lower() in PROSE_FENCE_LANGS


def parse_blocks(raw_text: str) -> list[ContentBlock]:
    """Rozbija odpowiedź na bloki tekstu Markdown i bloki ```...``` (również niedomknięte w streamie)."""
    normalized = raw_text.replace("\r\n", "\n").replace("\r", "\n")
    lines = normalized.split("\n")

    blocks: list[ContentBlock] = []
    text_buf: list[str] = []
    code_buf: list[str] = []

    in_code = False
    fence_char = ""
    fence_len = 0
    code_lang = ""

    def _flush_text() -> None:
        chunk = "\n".join(text_buf).strip("\n")
        text_buf.clear()
        if chunk.strip():
            blocks.append(ContentBlock(kind="text", text=chunk))

    for line in lines:
        if not in_code:
            m = _FENCE_OPEN_RE.match(line)
            if m:
                _flush_text()
                fence = m.group(1)
                fence_char = fence[0]
                fence_len = len(fence)
                code_lang = m.group(2).strip().split()[0] if m.group(2).strip() else ""
                code_buf = []
                in_code = True
                continue
            text_buf.append(line)
        else:
            stripped = line.lstrip(" ")
            if (
                len(line) - len(stripped) <= 3
                and stripped.startswith(fence_char * fence_len)
                and stripped.strip() == stripped.rstrip()
                and set(stripped.strip()) == {fence_char}
            ):
                blocks.append(
                    ContentBlock(
                        kind="code",
                        text="\n".join(code_buf),
                        lang=code_lang,
                        closed=True,
                    )
                )
                code_buf = []
                in_code = False
                fence_char = ""
                fence_len = 0
                code_lang = ""
            else:
                code_buf.append(line)

    if in_code:
        blocks.append(
            ContentBlock(
                kind="code",
                text="\n".join(code_buf),
                lang=code_lang,
                closed=False,
            )
        )
    else:
        _flush_text()

    if not blocks and raw_text:
        blocks.append(ContentBlock(kind="text", text=raw_text))

    return blocks


def _format_inline(text: str, palette: dict) -> str:
    tokens: list[str] = []
    bg_code = palette["bg_inline_code"]
    fg_code = palette["fg_inline_code"]
    code_font = palette["code_font_family"].replace("'", "")
    accent_txt = palette["accent_text"]

    def _stash_code(m: re.Match) -> str:
        raw = html.escape(m.group(1))
        tokens.append(
            f'<span style="font-family:\'{code_font}\',Consolas,monospace;'
            f'background-color:{bg_code};color:{fg_code};">&nbsp;{raw}&nbsp;</span>'
        )
        return f"\x00C{len(tokens) - 1}\x00"

    out = _INLINE_CODE_RE.sub(_stash_code, text)
    out = html.escape(out)

    out = _LINK_RE.sub(
        lambda m: f'<a href="{m.group(2)}" style="color:{accent_txt};text-decoration:underline;">{m.group(1)}</a>',
        out,
    )
    out = _BOLD_ITALIC_RE.sub(r"<b><i>\1</i></b>", out)
    out = _BOLD_RE.sub(lambda m: f"<b>{m.group(1) or m.group(2)}</b>", out)
    out = _ITALIC_RE.sub(lambda m: f"<i>{m.group(1) or m.group(2)}</i>", out)
    out = _STRIKE_RE.sub(r"<s>\1</s>", out)

    for idx, snippet in enumerate(tokens):
        out = out.replace(f"\x00C{idx}\x00", snippet)
    return out


def markdown_to_html(md_text: str, palette: dict) -> str:
    """Konwertuje podzbiór Markdown na czysty HTML kompatybilny z QLabel (RichText)."""
    lines = md_text.replace("\r\n", "\n").replace("\r", "\n").split("\n")
    parts: list[str] = []

    fg = palette["fg_primary"]
    muted = palette["fg_muted"]
    accent = palette["accent"]
    border = palette["border_strong"]
    chat_sz = palette["chat_font_size"]

    para_buf: list[str] = []

    def _flush_para() -> None:
        if not para_buf:
            return
        body = "<br>".join(_format_inline(ln, palette) for ln in para_buf)
        parts.append(f'<p style="margin:3px 0 6px 0;color:{fg};font-size:{chat_sz}px;line-height:140%;">{body}</p>')
        para_buf.clear()

    i = 0
    while i < len(lines):
        line = lines[i]
        if not line.strip():
            _flush_para()
            i += 1
            continue

        if _HR_RE.match(line):
            _flush_para()
            parts.append(f'<hr style="color:{border};">')
            i += 1
            continue

        m_h = _HEADING_RE.match(line)
        if m_h:
            _flush_para()
            level = len(m_h.group(1))
            size_delta = {1: 5, 2: 3, 3: 2, 4: 1}.get(level, 1)
            txt = _format_inline(m_h.group(2).strip(), palette)
            parts.append(
                f'<p style="margin:10px 0 4px 0;font-size:{chat_sz + size_delta}px;'
                f'font-weight:700;color:{fg};">{txt}</p>'
            )
            i += 1
            continue

        m_q = _QUOTE_RE.match(line)
        if m_q:
            _flush_para()
            q_lines: list[str] = []
            while i < len(lines):
                mq = _QUOTE_RE.match(lines[i])
                if not mq:
                    break
                q_lines.append(_format_inline(mq.group(1), palette))
                i += 1
            inner = "<br>".join(q_lines)
            parts.append(
                '<table cellspacing="0" cellpadding="0" style="margin:4px 0 6px 0;">'
                f'<tr><td width="3" bgcolor="{accent}"></td>'
                f'<td style="padding-left:10px;color:{muted};font-size:{chat_sz}px;">{inner}</td></tr></table>'
            )
            continue

        m_ul = _UL_RE.match(line)
        if m_ul:
            _flush_para()
            rows: list[str] = []
            while i < len(lines):
                mu = _UL_RE.match(lines[i])
                if not mu:
                    break
                indent = min(40, len(mu.group(1)) * 8)
                item_html = _format_inline(mu.group(3), palette)
                rows.append(
                    f'<tr><td valign="top" style="padding-left:{indent + 4}px;padding-right:7px;'
                    f'color:{accent};font-weight:700;">•</td>'
                    f'<td style="padding-bottom:3px;color:{fg};font-size:{chat_sz}px;">{item_html}</td></tr>'
                )
                i += 1
            parts.append(f'<table cellspacing="0" cellpadding="1" style="margin:2px 0 6px 0;">{"".join(rows)}</table>')
            continue

        m_ol = _OL_RE.match(line)
        if m_ol:
            _flush_para()
            rows = []
            while i < len(lines):
                mo = _OL_RE.match(lines[i])
                if not mo:
                    break
                indent = min(40, len(mo.group(1)) * 8)
                num = mo.group(2)
                item_html = _format_inline(mo.group(3), palette)
                rows.append(
                    f'<tr><td valign="top" align="right" style="padding-left:{indent + 2}px;padding-right:8px;'
                    f'color:{accent};font-weight:700;">{num}.</td>'
                    f'<td style="padding-bottom:3px;color:{fg};font-size:{chat_sz}px;">{item_html}</td></tr>'
                )
                i += 1
            parts.append(f'<table cellspacing="0" cellpadding="1" style="margin:2px 0 6px 0;">{"".join(rows)}</table>')
            continue

        para_buf.append(line)
        i += 1

    _flush_para()
    return "".join(parts) or html.escape(md_text)


def _fmt(color: str, bold: bool = False, italic: bool = False) -> QTextCharFormat:
    f = QTextCharFormat()
    f.setForeground(QColor(color))
    if bold:
        f.setFontWeight(QFont.Bold)
    if italic:
        f.setFontItalic(True)
    return f


class CodeSyntaxHighlighter(QSyntaxHighlighter):
    """Lekki highlighter składni w czystym PyQt5 (bez zewnętrznych bibliotek)."""

    _PY_KEYWORDS = (
        r"\b(?:and|as|assert|async|await|break|class|continue|def|del|elif|else|"
        r"except|False|finally|for|from|global|if|import|in|is|lambda|None|"
        r"nonlocal|not|or|pass|raise|return|True|try|while|with|yield)\b"
    )
    _PY_BUILTINS = (
        r"\b(?:print|len|range|list|dict|set|tuple|str|int|float|bool|open|"
        r"enumerate|zip|map|filter|sum|min|max|sorted|isinstance|type|Exception|"
        r"FileNotFoundError|ValueError|TypeError|KeyError|os|sys|Path)\b"
    )
    _GENERIC_KEYWORDS = (
        r"\b(?:function|const|let|var|return|if|else|for|while|switch|case|break|"
        r"continue|class|struct|enum|import|export|from|new|null|true|false|try|"
        r"catch|finally|throw|async|await|public|private|static|void|int|float|"
        r"double|bool|string|SELECT|FROM|WHERE|INSERT|INTO|UPDATE|DELETE|JOIN|"
        r"ORDER|BY|GROUP|LIMIT|CREATE|TABLE|DROP|ALTER|AND|OR|NOT|fn|mut|pub|"
        r"impl|match|use|package|defer|echo|exit|then|fi|done|do)\b"
    )

    def __init__(self, document, lang: str, palette: dict, enabled: bool = True) -> None:
        super().__init__(document)
        self._lang = lang.strip().lower()
        self._palette = palette
        self._enabled = enabled
        self._rules: list[tuple[QRegularExpression, QTextCharFormat]] = []
        self._tri_double_re = QRegularExpression(r'"""')
        self._tri_single_re = QRegularExpression(r"'''")
        self._rebuild_rules()

    def configure(self, lang: str, palette: dict, enabled: bool) -> None:
        self._lang = lang.strip().lower()
        self._palette = palette
        self._enabled = enabled
        self._rebuild_rules()
        self.rehighlight()

    def _rebuild_rules(self) -> None:
        self._rules.clear()
        if not self._enabled or is_prose_fence(self._lang):
            return

        p = self._palette
        kw = _fmt(p["code_kw"], bold=True)
        builtin = _fmt(p["code_builtin"])
        st = _fmt(p["code_str"])
        cmt = _fmt(p["code_cmt"], italic=True)
        num = _fmt(p["code_num"])
        func = _fmt(p["code_func"])
        key = _fmt(p["code_key"])

        if self._lang in ("py", "python"):
            self._rules.extend([
                (QRegularExpression(self._PY_KEYWORDS), kw),
                (QRegularExpression(self._PY_BUILTINS), builtin),
                (QRegularExpression(r"\b(?:def|class)\s+([A-Za-z_][A-Za-z0-9_]*)"), func),
                (QRegularExpression(r"@[A-Za-z_][A-Za-z0-9_\.]*"), num),
                (QRegularExpression(r"\b\d+(?:\.\d+)?\b"), num),
                (QRegularExpression(r'"(?:\\.|[^"\\])*"'), st),
                (QRegularExpression(r"'(?:\\.|[^'\\])*'"), st),
                (QRegularExpression(r"#[^\n]*"), cmt),
            ])
        elif self._lang == "json":
            self._rules.extend([
                (QRegularExpression(r'"(?:\\.|[^"\\])*"(?=\s*:)'), key),
                (QRegularExpression(r'(?<=:\s*)"(?:\\.|[^"\\])*"'), st),
                (QRegularExpression(r"\b(?:true|false|null)\b"), kw),
                (QRegularExpression(r"-?\b\d+(?:\.\d+)?\b"), num),
            ])
        else:
            self._rules.extend([
                (QRegularExpression(self._GENERIC_KEYWORDS), kw),
                (QRegularExpression(r"\b\d+(?:\.\d+)?\b"), num),
                (QRegularExpression(r'"(?:\\.|[^"\\])*"'), st),
                (QRegularExpression(r"'(?:\\.|[^'\\])*'"), st),
                (QRegularExpression(r"(?://|#)[^\n]*"), cmt),
                (QRegularExpression(r"--[^\n]*"), cmt),
            ])

    def _highlight_multiline_python(self, text: str) -> None:
        st_fmt = _fmt(self._palette["code_str"])
        for marker, state_id in (('"""', 1), ("'''", 2)):
            start = 0
            if self.previousBlockState() == state_id:
                start = 0
                add = 0
            else:
                start = text.find(marker)
                add = len(marker)

            while start >= 0:
                end = text.find(marker, start + add)
                if end == -1:
                    self.setCurrentBlockState(state_id)
                    self.setFormat(start, len(text) - start, st_fmt)
                    return
                length = end - start + len(marker)
                self.setFormat(start, length, st_fmt)
                start = text.find(marker, start + length)
                add = len(marker)

    def highlightBlock(self, text: str) -> None:
        if not self._enabled or is_prose_fence(self._lang):
            return

        for pattern, fmt in self._rules:
            it = pattern.globalMatch(text)
            while it.hasNext():
                m = it.next()
                if m.lastCapturedIndex() >= 1 and m.capturedStart(1) >= 0:
                    self.setFormat(m.capturedStart(1), m.capturedLength(1), fmt)
                else:
                    self.setFormat(m.capturedStart(), m.capturedLength(), fmt)

        self.setCurrentBlockState(0)
        if self._lang in ("py", "python"):
            self._highlight_multiline_python(text)