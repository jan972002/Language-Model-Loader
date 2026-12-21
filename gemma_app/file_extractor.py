import csv
import email
import hashlib
import io
import json
import re
import shutil
import sqlite3
import subprocess
import tarfile
import urllib.parse
import xml.etree.ElementTree as ET
import zipfile
from dataclasses import dataclass, field
from email import policy as email_policy
from html.parser import HTMLParser
from pathlib import Path

from .config import FilesAndLimitsConfig

_DATA_URI_RE = re.compile(r"data:[a-zA-Z0-9/+.-]+;base64,[A-Za-z0-9+/=\s]{64,}", re.IGNORECASE)
_META_CHARSET_RE = re.compile(
    rb"""<meta[^>]+charset=["']?([a-zA-Z0-9_\-]+)""",
    re.IGNORECASE,
)
_HTML_COMMENT_RE = re.compile(r"<!--.*?-->", re.DOTALL)
_SKIP_BLOCK_RE = re.compile(
    r"<(script|style|noscript|template)\b[^>]*>.*?</\1\s*>",
    re.IGNORECASE | re.DOTALL,
)
_UNCLOSED_SKIP_RE = re.compile(
    r"<(script|style|noscript|template)\b[^>]*>.*$",
    re.IGNORECASE | re.DOTALL,
)
_SVG_BLOCK_RE = re.compile(r"<svg\b[^>]*>.*?</svg\s*>", re.IGNORECASE | re.DOTALL)
_TITLE_RE = re.compile(r"<title\b[^>]*>(.*?)</title\s*>", re.IGNORECASE | re.DOTALL)
_META_DESC_RE = re.compile(
    r"""<meta[^>]+name=["']description["'][^>]+content=["'](.*?)["']"""
    r"""|<meta[^>]+content=["'](.*?)["'][^>]+name=["']description["']""",
    re.IGNORECASE | re.DOTALL,
)
_SRT_INDEX_RE = re.compile(r"^\d+$")
_SRT_TIME_RE = re.compile(r"^\d{1,2}:\d{2}:\d{2}[,.]\d{3}\s*-->\s*\d{1,2}:\d{2}:\d{2}[,.]\d{3}")
_VTT_TIME_RE = re.compile(r"^(?:\d{1,2}:)?\d{2}:\d{2}\.\d{3}\s*-->\s*(?:\d{1,2}:)?\d{2}:\d{2}\.\d{3}")
_CELL_REF_RE = re.compile(r"^([A-Za-z]+)")
_XML_TAG_LOCAL_RE = re.compile(r"\{[^}]+\}")


@dataclass
class ExtractionResult:
    ok: bool
    text: str = ""
    extractor: str = ""
    summary: str = ""
    error: str = ""
    image_paths: list[Path] = field(default_factory=list)
    was_truncated: bool = False


def _local_tag(tag: str) -> str:
    return _XML_TAG_LOCAL_RE.sub("", tag)


def _clean_whitespace(text: str) -> str:
    lines = [
        re.sub(r"[ \t]+", " ", ln).strip()
        for ln in text.replace("\r\n", "\n").replace("\r", "\n").split("\n")
    ]
    out: list[str] = []
    blank_run = 0
    for ln in lines:
        if not ln:
            blank_run += 1
            if blank_run <= 1 and out:
                out.append("")
        else:
            blank_run = 0
            out.append(ln)
    return "\n".join(out).strip()


def _format_size(num_bytes: int) -> str:
    if num_bytes < 1024:
        return f"{num_bytes} B"
    if num_bytes < 1024 * 1024:
        return f"{num_bytes / 1024:.1f} KB"
    return f"{num_bytes / (1024 * 1024):.1f} MB"


def _decode_bytes(data: bytes, hint_charset: str | None = None) -> tuple[str, str]:
    if not data:
        return "", "utf-8"
    if data.startswith(b"\xef\xbb\xbf"):
        return data.decode("utf-8-sig", errors="replace"), "utf-8-sig"
    if data.startswith((b"\xff\xfe", b"\xfe\xff")):
        return data.decode("utf-16", errors="replace"), "utf-16"
    if data.startswith((b"\xff\xfe\x00\x00", b"\x00\x00\xfe\xff")):
        return data.decode("utf-32", errors="replace"), "utf-32"

    candidates: list[str] = []
    if hint_charset:
        norm = hint_charset.strip().lower()
        if norm == "windows-1250":
            norm = "cp1250"
        elif norm == "windows-1252":
            norm = "cp1252"
        candidates.append(norm)
    candidates.extend(["utf-8", "cp1250", "iso-8859-2", "cp1252"])

    seen: set[str] = set()
    for enc in candidates:
        if enc in seen:
            continue
        seen.add(enc)
        try:
            return data.decode(enc), enc
        except (LookupError, UnicodeDecodeError):
            continue
    return data.decode("latin-1", errors="replace"), "latin-1"


def _looks_binary(sample: bytes) -> bool:
    if not sample:
        return False
    if sample.startswith((b"\xff\xfe", b"\xfe\xff", b"\xff\xfe\x00\x00", b"\x00\x00\xfe\xff")):
        return False
    return b"\x00" in sample


def _read_bytes_capped(path: Path, cap: int) -> tuple[bytes, bool]:
    size = path.stat().st_size
    with path.open("rb") as fh:
        data = fh.read(cap)
    return data, size > cap


def _raw_cap(cfg: FilesAndLimitsConfig) -> int:
    return max(1024, min(cfg.max_raw_text_bytes, cfg.max_file_read_chars))


class _RichHTMLParser(HTMLParser):
    _SKIP_TAGS = {"script", "style", "svg", "noscript", "template", "head"}
    _HEADING_TAGS = {"h1": "# ", "h2": "## ", "h3": "### ", "h4": "#### ", "h5": "##### ", "h6": "###### "}
    _BLOCK_TAGS = {"p", "div", "section", "article", "header", "footer", "blockquote", "pre", "hr", "main"}

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self._skip_depth = 0
        self._out: list[str] = []
        self._in_row = False
        self._in_cell = False
        self._row_cells: list[str] = []
        self._cell_buf: list[str] = []

    def _emit_line_break(self) -> None:
        if self._in_cell:
            self._cell_buf.append(" ")
        elif self._out and not self._out[-1].endswith("\n"):
            self._out.append("\n")

    def handle_starttag(self, tag: str, attrs) -> None:
        t = tag.lower()
        if t in self._SKIP_TAGS:
            self._skip_depth += 1
            return
        if self._skip_depth > 0:
            return
        if t == "tr":
            self._in_row = True
            self._row_cells = []
            self._in_cell = False
        elif t in ("td", "th") and self._in_row:
            self._in_cell = True
            self._cell_buf = []
        elif t == "br":
            self._emit_line_break()
        elif t == "li":
            self._emit_line_break()
            if not self._in_cell:
                self._out.append("- ")
        elif t in self._HEADING_TAGS:
            self._emit_line_break()
            if not self._in_cell:
                self._out.append(self._HEADING_TAGS[t])
        elif t in self._BLOCK_TAGS:
            self._emit_line_break()

    def handle_endtag(self, tag: str) -> None:
        t = tag.lower()
        if t in self._SKIP_TAGS:
            if self._skip_depth > 0:
                self._skip_depth -= 1
            return
        if self._skip_depth > 0:
            return
        if t in ("td", "th") and self._in_cell:
            cell_txt = re.sub(r"\s+", " ", "".join(self._cell_buf)).strip()
            self._row_cells.append(cell_txt)
            self._cell_buf = []
            self._in_cell = False
        elif t == "tr" and self._in_row:
            if any(c for c in self._row_cells):
                if self._out and not self._out[-1].endswith("\n"):
                    self._out.append("\n")
                self._out.append(" | ".join(self._row_cells) + "\n")
            self._row_cells = []
            self._in_row = False
            self._in_cell = False
        elif t in self._BLOCK_TAGS or t in self._HEADING_TAGS or t == "li":
            self._emit_line_break()

    def handle_data(self, data: str) -> None:
        if self._skip_depth > 0 or not data:
            return
        if self._in_cell:
            self._cell_buf.append(data)
        else:
            self._out.append(data)

    def get_text(self) -> str:
        return _clean_whitespace("".join(self._out))


def _extract_html_from_string(raw_html: str) -> tuple[str, str]:
    title_match = _TITLE_RE.search(raw_html)
    title = _clean_whitespace(re.sub(r"<[^>]+>", "", title_match.group(1))) if title_match else ""

    desc_match = _META_DESC_RE.search(raw_html)
    desc = ""
    if desc_match:
        desc = _clean_whitespace(desc_match.group(1) or desc_match.group(2) or "")

    cleaned = _DATA_URI_RE.sub("[base64]", raw_html)
    cleaned = _HTML_COMMENT_RE.sub("", cleaned)
    cleaned = _SKIP_BLOCK_RE.sub("", cleaned)
    cleaned = _UNCLOSED_SKIP_RE.sub("", cleaned)
    cleaned = _SVG_BLOCK_RE.sub(" [SVG] ", cleaned)

    engine = "html.parser"
    try:
        from bs4 import BeautifulSoup

        try:
            soup = BeautifulSoup(cleaned, "lxml")
            engine = "bs4+lxml"
        except Exception:
            soup = BeautifulSoup(cleaned, "html.parser")
            engine = "bs4"
        cleaned = str(soup)
    except Exception:
        pass

    parser = _RichHTMLParser()
    parser.feed(cleaned)
    parser.close()
    body = parser.get_text()

    header_lines: list[str] = []
    if title:
        header_lines.append(f"Tytuł strony: {title}")
    if desc:
        header_lines.append(f"Opis (meta description): {desc}")

    if header_lines and body:
        return "\n".join(header_lines) + "\n\n" + body, engine
    if body:
        return body, engine
    if header_lines:
        return "\n".join(header_lines), engine
    fallback = _clean_whitespace(re.sub(r"<[^>]+>", " ", cleaned))
    return fallback, f"{engine}+regex"


def _extract_html_file(path: Path, cfg: FilesAndLimitsConfig) -> ExtractionResult:
    cap = max(4096, min(cfg.max_html_bytes, cfg.max_file_read_chars))
    raw_bytes, was_cut = _read_bytes_capped(path, cap)
    m_cs = _META_CHARSET_RE.search(raw_bytes[:16384])
    hint = m_cs.group(1).decode("ascii", errors="ignore") if m_cs else None
    raw_str, enc = _decode_bytes(raw_bytes, hint)

    if path.suffix.lower() in (".mht", ".mhtml"):
        msg = email.message_from_bytes(raw_bytes, policy=email_policy.default)
        html_part = ""
        plain_part = ""
        for part in msg.walk():
            ctype = part.get_content_type()
            if ctype == "text/html" and not html_part:
                html_part = part.get_content()
            elif ctype == "text/plain" and not plain_part:
                plain_part = part.get_content()
        if html_part:
            raw_str = html_part
            enc = "mhtml"
        elif plain_part:
            return ExtractionResult(
                ok=True,
                text=_clean_whitespace(plain_part),
                extractor="mhtml(text/plain)",
                summary=f"MHTML, {len(plain_part)} zn.",
                was_truncated=was_cut,
            )

    text, engine = _extract_html_from_string(raw_str)
    if not text:
        return ExtractionResult(
            ok=False,
            error=f"Plik HTML '{path.name}' nie zawiera czytelnego tekstu (być może cała treść jest generowana dynamicznie przez JavaScript).",
        )
    return ExtractionResult(
        ok=True,
        text=text,
        extractor=f"HTML ({engine}, {enc})",
        summary=f"HTML {engine}, {enc}, {_format_size(len(raw_bytes))} -> {len(text)} zn.",
        was_truncated=was_cut,
    )


def _render_pdf_pages_with_fitz(doc, path: Path, cfg: FilesAndLimitsConfig) -> list[Path]:
    import fitz

    cfg.temp_media_dir.mkdir(parents=True, exist_ok=True)
    st = path.stat()
    out_paths: list[Path] = []
    pages_to_render = min(len(doc), max(0, cfg.pdf_max_render_pages))

    for idx in range(pages_to_render):
        sig = f"{path.resolve()}|{st.st_size}|{st.st_mtime_ns}|p{idx}|{cfg.max_image_side_px}"
        digest = hashlib.sha1(sig.encode("utf-8", errors="ignore")).hexdigest()[:12]
        dst = cfg.temp_media_dir / f"pdf_{digest}_p{idx + 1}.png"
        if not (dst.is_file() and dst.stat().st_size > 0):
            page = doc[idx]
            rect = page.rect
            max_dim = max(1.0, rect.width, rect.height)
            zoom = min(2.0, cfg.max_image_side_px / max_dim)
            pix = page.get_pixmap(matrix=fitz.Matrix(zoom, zoom), alpha=False)
            pix.save(str(dst))
        if dst.is_file() and dst.stat().st_size > 0:
            out_paths.append(dst)
    return out_paths


def _extract_pdf(path: Path, cfg: FilesAndLimitsConfig) -> ExtractionResult:
    max_pages = max(1, cfg.pdf_max_text_pages)
    fitz_err = ""

    # 1) PyMuPDF (fitz) — tekst + automatyczny render skanów do PNG
    try:
        import fitz

        doc = fitz.open(str(path))
        try:
            if doc.is_encrypted and not doc.authenticate(""):
                return ExtractionResult(ok=False, error=f"Plik PDF '{path.name}' jest zaszyfrowany hasłem.")
            total_pages = len(doc)
            chunks: list[str] = []
            text_chars = 0
            for i in range(min(total_pages, max_pages)):
                ptxt = (doc[i].get_text("text") or "").strip()
                if ptxt:
                    chunks.append(f"--- Strona {i + 1}/{total_pages} ---\n{ptxt}")
                    text_chars += len(ptxt)
            full_text = "\n\n".join(chunks).strip()
            was_trunc = total_pages > max_pages

            if text_chars < cfg.pdf_min_text_chars_for_scan and total_pages > 0:
                if cfg.pdf_max_render_pages > 0:
                    images = _render_pdf_pages_with_fitz(doc, path, cfg)
                    note = (
                        f"Ten PDF ({total_pages} str.) ma znikomą ilość tekstu (wygląda na skan lub grafikę). "
                        f"Wyrenderowano pierwsze {len(images)} str. jako obrazy i załączono do analizy wizyjnej."
                    )
                    if full_text:
                        note += f"\n\nWarstwa tekstowa:\n{full_text}"
                    return ExtractionResult(
                        ok=True,
                        text=note,
                        extractor="PyMuPDF (vision render)",
                        summary=f"PDF skan/grafika ({total_pages} str.), wyrenderowano {len(images)} PNG",
                        image_paths=images,
                        was_truncated=total_pages > len(images),
                    )
                if not full_text:
                    return ExtractionResult(
                        ok=False,
                        error=(
                            f"PDF '{path.name}' wygląda na skan/grafikę (poniżej progu {cfg.pdf_min_text_chars_for_scan} zn.), "
                            "a w ustawieniach renderowanie stron PDF do obrazów jest wyłączone (0 str.)."
                        ),
                    )

            return ExtractionResult(
                ok=True,
                text=full_text,
                extractor="PyMuPDF",
                summary=f"PDF ({total_pages} str.), {len(full_text)} zn.",
                was_truncated=was_trunc,
            )
        finally:
            doc.close()
    except ImportError:
        pass
    except Exception as exc:
        fitz_err = str(exc)

    # 2) pypdf
    try:
        from pypdf import PdfReader

        reader = PdfReader(str(path))
        if reader.is_encrypted:
            try:
                if not reader.decrypt(""):
                    return ExtractionResult(ok=False, error=f"Plik PDF '{path.name}' jest zaszyfrowany hasłem.")
            except Exception:
                return ExtractionResult(ok=False, error=f"Plik PDF '{path.name}' jest zaszyfrowany hasłem.")
        total_pages = len(reader.pages)
        chunks = []
        for i in range(min(total_pages, max_pages)):
            ptxt = (reader.pages[i].extract_text() or "").strip()
            if ptxt:
                chunks.append(f"--- Strona {i + 1}/{total_pages} ---\n{ptxt}")
        full_text = "\n\n".join(chunks).strip()
        if not full_text:
            return ExtractionResult(
                ok=False,
                error=(
                    f"PDF '{path.name}' nie ma warstwy tekstowej (wygląda na skan/obraz). "
                    "Zainstaluj PyMuPDF: pip install pymupdf — wtedy strony zostaną automatycznie "
                    "wyrenderowane jako obrazy dla Gemma 3."
                ),
            )
        return ExtractionResult(
            ok=True,
            text=full_text,
            extractor="pypdf",
            summary=f"PDF ({total_pages} str.), {len(full_text)} zn.",
            was_truncated=total_pages > max_pages,
        )
    except ImportError:
        pass
    except Exception:
        pass

    # 3) pdfplumber
    try:
        import pdfplumber

        with pdfplumber.open(str(path)) as pdf:
            total_pages = len(pdf.pages)
            chunks = []
            for i in range(min(total_pages, max_pages)):
                page = pdf.pages[i]
                ptxt = (page.extract_text() or "").strip()
                if ptxt:
                    chunks.append(f"--- Strona {i + 1}/{total_pages} ---\n{ptxt}")
            full_text = "\n\n".join(chunks).strip()
            if full_text:
                return ExtractionResult(
                    ok=True,
                    text=full_text,
                    extractor="pdfplumber",
                    summary=f"PDF ({total_pages} str.), {len(full_text)} zn.",
                    was_truncated=total_pages > max_pages,
                )
    except ImportError:
        pass
    except Exception:
        pass

    # 4) pdftotext CLI w PATH
    pdftotext = shutil.which("pdftotext")
    if pdftotext:
        try:
            proc = subprocess.run(
                [pdftotext, "-layout", str(path), "-"],
                capture_output=True,
                timeout=15,
            )
            if proc.returncode == 0 and proc.stdout:
                txt, enc = _decode_bytes(proc.stdout)
                txt = _clean_whitespace(txt)
                if txt:
                    return ExtractionResult(
                        ok=True,
                        text=txt,
                        extractor=f"pdftotext ({enc})",
                        summary=f"PDF pdftotext, {len(txt)} zn.",
                    )
        except Exception:
            pass

    detail = f"\nBłąd PyMuPDF: {fitz_err}" if fitz_err else ""
    return ExtractionResult(
        ok=False,
        error=(
            f"Nie można odczytać pliku PDF '{path.name}', ponieważ w środowisku Python brakuje biblioteki PDF.{detail}\n"
            "Zainstaluj ją jedną komendą (polecane PyMuPDF — obsługuje też skany jako obrazy):\n"
            "pip install pymupdf"
        ),
    )


def _extract_docx_stdlib(path: Path) -> str:
    with zipfile.ZipFile(path, "r") as zf:
        if "word/document.xml" not in zf.namelist():
            raise ValueError("Brak word/document.xml w archiwum DOCX.")
        root = ET.fromstring(zf.read("word/document.xml"))

    body = next((el for el in root if _local_tag(el.tag) == "body"), root)

    def _para_text(p_el) -> str:
        buf: list[str] = []
        for sub in p_el.iter():
            tag = _local_tag(sub.tag)
            if tag == "t" and sub.text:
                buf.append(sub.text)
            elif tag == "tab":
                buf.append("\t")
            elif tag in ("br", "cr"):
                buf.append("\n")
        return "".join(buf).strip()

    lines: list[str] = []
    for child in body:
        tag = _local_tag(child.tag)
        if tag == "p":
            txt = _para_text(child)
            if txt:
                lines.append(txt)
        elif tag == "tbl":
            for tr in child:
                if _local_tag(tr.tag) != "tr":
                    continue
                cells: list[str] = []
                for tc in tr:
                    if _local_tag(tc.tag) != "tc":
                        continue
                    c_lines = [_para_text(p) for p in tc if _local_tag(p.tag) == "p"]
                    cells.append(" / ".join(x for x in c_lines if x))
                if any(cells):
                    lines.append(" | ".join(cells))
    return _clean_whitespace("\n".join(lines))


def _extract_docx(path: Path) -> ExtractionResult:
    try:
        import docx
        from docx.oxml.ns import qn
        from docx.table import Table
        from docx.text.paragraph import Paragraph

        doc = docx.Document(str(path))
        lines: list[str] = []
        for child in doc.element.body.iterchildren():
            if child.tag == qn("w:p"):
                txt = Paragraph(child, doc).text.strip()
                if txt:
                    lines.append(txt)
            elif child.tag == qn("w:tbl"):
                tbl = Table(child, doc)
                for row in tbl.rows:
                    cells = [c.text.replace("\n", " / ").strip() for c in row.cells]
                    if any(cells):
                        lines.append(" | ".join(cells))
        txt = _clean_whitespace("\n".join(lines))
        return ExtractionResult(ok=True, text=txt, extractor="python-docx", summary=f"DOCX, {len(txt)} zn.")
    except ImportError:
        pass
    except Exception:
        pass

    try:
        txt = _extract_docx_stdlib(path)
        return ExtractionResult(ok=True, text=txt, extractor="DOCX (stdlib XML)", summary=f"DOCX, {len(txt)} zn.")
    except Exception as exc:
        return ExtractionResult(ok=False, error=f"Nie udało się odczytać pliku DOCX '{path.name}': {exc}")


def _extract_doc_legacy(path: Path, cfg: FilesAndLimitsConfig) -> ExtractionResult:
    antiword = shutil.which("antiword")
    if antiword:
        try:
            proc = subprocess.run([antiword, str(path)], capture_output=True, timeout=15)
            if proc.returncode == 0 and proc.stdout:
                txt, _ = _decode_bytes(proc.stdout)
                txt = _clean_whitespace(txt)
                if txt:
                    return ExtractionResult(ok=True, text=txt, extractor="antiword", summary=f"DOC, {len(txt)} zn.")
        except Exception:
            pass
    soffice = shutil.which("soffice") or shutil.which("libreoffice")
    if soffice:
        try:
            cfg.temp_media_dir.mkdir(parents=True, exist_ok=True)
            proc = subprocess.run(
                [soffice, "--headless", "--convert-to", "txt:Text", "--outdir", str(cfg.temp_media_dir), str(path)],
                capture_output=True,
                timeout=30,
            )
            out_txt = cfg.temp_media_dir / f"{path.stem}.txt"
            if proc.returncode == 0 and out_txt.is_file():
                raw, _ = _read_bytes_capped(out_txt, _raw_cap(cfg))
                txt, _ = _decode_bytes(raw)
                txt = _clean_whitespace(txt)
                out_txt.unlink(missing_ok=True)
                if txt:
                    return ExtractionResult(ok=True, text=txt, extractor="LibreOffice", summary=f"DOC, {len(txt)} zn.")
        except Exception:
            pass
    return ExtractionResult(
        ok=False,
        error=(
            f"Stary binarny format Word (.doc) '{path.name}' wymaga LibreOffice (soffice) lub antiword w PATH. "
            "Najprościej zapisz plik jako .docx albo .pdf."
        ),
    )


def _col_ref_to_idx(ref: str) -> int:
    m = _CELL_REF_RE.match(ref or "")
    if not m:
        return -1
    idx = 0
    for ch in m.group(1).upper():
        idx = idx * 26 + (ord(ch) - ord("A") + 1)
    return idx - 1


def _extract_xlsx_stdlib(path: Path, cfg: FilesAndLimitsConfig) -> tuple[str, bool]:
    max_rows = max(1, cfg.max_table_rows)
    max_cols = max(1, cfg.max_table_cols)

    with zipfile.ZipFile(path, "r") as zf:
        names = set(zf.namelist())
        shared: list[str] = []
        if "xl/sharedStrings.xml" in names:
            ss_root = ET.fromstring(zf.read("xl/sharedStrings.xml"))
            for si in ss_root:
                if _local_tag(si.tag) == "si":
                    shared.append("".join(el.text or "" for el in si.iter() if _local_tag(el.tag) == "t"))

        sheet_entries: list[tuple[str, str]] = []
        if "xl/workbook.xml" in names and "xl/_rels/workbook.xml.rels" in names:
            rels_root = ET.fromstring(zf.read("xl/_rels/workbook.xml.rels"))
            rid_to_target: dict[str, str] = {}
            for rel in rels_root:
                rid = rel.attrib.get("Id")
                tgt = rel.attrib.get("Target", "")
                if rid and tgt:
                    norm = tgt.lstrip("/")
                    if not norm.startswith("xl/"):
                        norm = f"xl/{norm}"
                    rid_to_target[rid] = norm
            wb_root = ET.fromstring(zf.read("xl/workbook.xml"))
            for sh in wb_root.iter():
                if _local_tag(sh.tag) == "sheet":
                    sname = sh.attrib.get("name", "Arkusz")
                    rid = next((v for k, v in sh.attrib.items() if k.endswith("}id") or k == "id"), "")
                    target = rid_to_target.get(rid, "")
                    if target in names:
                        sheet_entries.append((sname, target))

        if not sheet_entries:
            ws = sorted(n for n in names if n.startswith("xl/worksheets/sheet") and n.endswith(".xml"))
            sheet_entries = [(Path(w).stem, w) for w in ws]

        out_parts: list[str] = []
        truncated = False
        for sname, sxml in sheet_entries[:12]:
            root = ET.fromstring(zf.read(sxml))
            rows_txt: list[str] = []
            row_count = 0
            for row_el in root.iter():
                if _local_tag(row_el.tag) != "row":
                    continue
                vals: dict[int, str] = {}
                next_col = 0
                for c_el in row_el:
                    if _local_tag(c_el.tag) != "c":
                        continue
                    cidx = _col_ref_to_idx(c_el.attrib.get("r", ""))
                    if cidx < 0:
                        cidx = next_col
                    next_col = cidx + 1
                    if cidx >= max_cols:
                        continue
                    ctype = c_el.attrib.get("t", "")
                    if ctype == "inlineStr":
                        val = "".join(t.text or "" for t in c_el.iter() if _local_tag(t.tag) == "t")
                    else:
                        v_el = next((x for x in c_el if _local_tag(x.tag) == "v"), None)
                        raw_v = v_el.text if (v_el is not None and v_el.text is not None) else ""
                        if ctype == "s" and raw_v.isdigit():
                            si_i = int(raw_v)
                            val = shared[si_i] if 0 <= si_i < len(shared) else raw_v
                        else:
                            val = raw_v
                    val = val.replace("\n", " ").strip()
                    if val:
                        vals[cidx] = val
                if not vals:
                    continue
                row_count += 1
                if row_count > max_rows:
                    truncated = True
                    rows_txt.append(f"...(więcej niż {max_rows} wierszy, ucięto)")
                    break
                max_c = min(max_cols - 1, max(vals.keys()))
                rows_txt.append(" | ".join(vals.get(ci, "") for ci in range(max_c + 1)))
            if rows_txt:
                out_parts.append(f"### Arkusz: {sname}\n" + "\n".join(rows_txt))
        return "\n\n".join(out_parts), truncated


def _extract_xlsx(path: Path, cfg: FilesAndLimitsConfig) -> ExtractionResult:
    max_rows = max(1, cfg.max_table_rows)
    max_cols = max(1, cfg.max_table_cols)

    try:
        import openpyxl

        wb = openpyxl.load_workbook(str(path), read_only=True, data_only=True)
        try:
            out_parts: list[str] = []
            truncated = False
            for sname in wb.sheetnames[:12]:
                ws = wb[sname]
                rows_txt: list[str] = []
                for idx, row in enumerate(ws.iter_rows(values_only=True)):
                    if idx >= max_rows:
                        truncated = True
                        rows_txt.append(f"...(więcej niż {max_rows} wierszy, ucięto)")
                        break
                    cells = ["" if v is None else str(v).replace("\n", " ").strip() for v in row[:max_cols]]
                    while cells and cells[-1] == "":
                        cells.pop()
                    if any(cells):
                        rows_txt.append(" | ".join(cells))
                if rows_txt:
                    out_parts.append(f"### Arkusz: {sname}\n" + "\n".join(rows_txt))
            text = "\n\n".join(out_parts)
            return ExtractionResult(
                ok=True,
                text=text,
                extractor="openpyxl",
                summary=f"Excel ({len(wb.sheetnames)} ark.), {len(text)} zn.",
                was_truncated=truncated,
            )
        finally:
            wb.close()
    except ImportError:
        pass
    except Exception:
        pass

    try:
        text, truncated = _extract_xlsx_stdlib(path, cfg)
        return ExtractionResult(
            ok=True,
            text=text,
            extractor="XLSX (stdlib XML)",
            summary=f"XLSX, {len(text)} zn.",
            was_truncated=truncated,
        )
    except Exception as exc:
        return ExtractionResult(ok=False, error=f"Nie udało się odczytać pliku Excel '{path.name}': {exc}")


def _extract_xls(path: Path, cfg: FilesAndLimitsConfig) -> ExtractionResult:
    max_rows = max(1, cfg.max_table_rows)
    max_cols = max(1, cfg.max_table_cols)

    try:
        import xlrd

        wb = xlrd.open_workbook(str(path))
        parts: list[str] = []
        truncated = False
        for sidx in range(min(wb.nsheets, 12)):
            sh = wb.sheet_by_index(sidx)
            rows_txt: list[str] = []
            for r in range(min(sh.nrows, max_rows)):
                vals = [str(sh.cell_value(r, c)).replace("\n", " ").strip() for c in range(min(sh.ncols, max_cols))]
                while vals and vals[-1] == "":
                    vals.pop()
                if any(vals):
                    rows_txt.append(" | ".join(vals))
            if sh.nrows > max_rows:
                truncated = True
                rows_txt.append(f"...(ucięto na {max_rows} wierszach z {sh.nrows})")
            if rows_txt:
                parts.append(f"### Arkusz: {sh.name}\n" + "\n".join(rows_txt))
        text = "\n\n".join(parts)
        return ExtractionResult(ok=True, text=text, extractor="xlrd", summary=f"XLS, {len(text)} zn.", was_truncated=truncated)
    except ImportError:
        return ExtractionResult(
            ok=False,
            error=f"Format .xls ('{path.name}') wymaga biblioteki xlrd: pip install xlrd (albo zapisz jako .xlsx).",
        )
    except Exception as exc:
        return ExtractionResult(ok=False, error=f"Nie udało się odczytać pliku .xls '{path.name}': {exc}")


def _extract_pptx_stdlib(path: Path) -> str:
    def _slide_num(name: str) -> int:
        m = re.search(r"(\d+)\.xml$", name)
        return int(m.group(1)) if m else 0

    with zipfile.ZipFile(path, "r") as zf:
        slides = sorted(
            (n for n in zf.namelist() if n.startswith("ppt/slides/slide") and n.endswith(".xml")),
            key=_slide_num,
        )
        parts: list[str] = []
        for idx, sfile in enumerate(slides[:60], start=1):
            root = ET.fromstring(zf.read(sfile))
            lines: list[str] = []
            for p_el in root.iter():
                if _local_tag(p_el.tag) == "p":
                    txt = "".join(t.text or "" for t in p_el.iter() if _local_tag(t.tag) == "t").strip()
                    if txt:
                        lines.append(txt)
            note_file = f"ppt/notesSlides/notesSlide{_slide_num(sfile)}.xml"
            if note_file in zf.namelist():
                nroot = ET.fromstring(zf.read(note_file))
                ntxt = " ".join(
                    t.text.strip()
                    for t in nroot.iter()
                    if _local_tag(t.tag) == "t" and t.text and t.text.strip()
                )
                if ntxt:
                    lines.append(f"[Notatka]: {ntxt}")
            if lines:
                parts.append(f"--- Slajd {idx} ---\n" + "\n".join(lines))
    return "\n\n".join(parts)


def _extract_pptx(path: Path) -> ExtractionResult:
    try:
        from pptx import Presentation

        prs = Presentation(str(path))
        parts: list[str] = []
        for idx, slide in enumerate(prs.slides[:60], start=1):
            lines: list[str] = []
            for shape in slide.shapes:
                if shape.has_text_frame:
                    txt = shape.text_frame.text.strip()
                    if txt:
                        lines.append(txt)
                if shape.has_table:
                    for row in shape.table.rows:
                        cells = [c.text.replace("\n", " ").strip() for c in row.cells]
                        if any(cells):
                            lines.append(" | ".join(cells))
            if slide.has_notes_slide and slide.notes_slide.notes_text_frame:
                ntxt = slide.notes_slide.notes_text_frame.text.strip()
                if ntxt:
                    lines.append(f"[Notatka]: {ntxt}")
            if lines:
                parts.append(f"--- Slajd {idx} ---\n" + "\n".join(lines))
        txt = _clean_whitespace("\n\n".join(parts))
        return ExtractionResult(ok=True, text=txt, extractor="python-pptx", summary=f"PPTX ({len(prs.slides)} sl.), {len(txt)} zn.")
    except ImportError:
        pass
    except Exception:
        pass

    try:
        txt = _clean_whitespace(_extract_pptx_stdlib(path))
        return ExtractionResult(ok=True, text=txt, extractor="PPTX (stdlib XML)", summary=f"PPTX, {len(txt)} zn.")
    except Exception as exc:
        return ExtractionResult(ok=False, error=f"Nie udało się odczytać prezentacji PPTX '{path.name}': {exc}")


def _extract_opendoc(path: Path) -> ExtractionResult:
    try:
        with zipfile.ZipFile(path, "r") as zf:
            if "content.xml" not in zf.namelist():
                return ExtractionResult(ok=False, error=f"Brak content.xml w pliku '{path.name}'.")
            root = ET.fromstring(zf.read("content.xml"))
        lines: list[str] = []
        for el in root.iter():
            tag = _local_tag(el.tag)
            if tag == "table-row":
                row_cells: list[str] = []
                for cell in el:
                    if _local_tag(cell.tag) == "table-cell":
                        ct = " ".join("".join(x.itertext()).strip() for x in cell if _local_tag(x.tag) == "p")
                        row_cells.append(ct.strip())
                if any(row_cells):
                    lines.append(" | ".join(row_cells))
            elif tag in ("h", "p"):
                txt = "".join(el.itertext()).strip()
                if txt and not any(txt in prev for prev in lines[-2:]):
                    lines.append(txt)
        txt = _clean_whitespace("\n".join(lines))
        return ExtractionResult(ok=True, text=txt, extractor="OpenDocument (stdlib)", summary=f"{path.suffix.upper()}, {len(txt)} zn.")
    except Exception as exc:
        return ExtractionResult(ok=False, error=f"Nie udało się odczytać pliku '{path.name}': {exc}")


def _extract_epub(path: Path, cfg: FilesAndLimitsConfig) -> ExtractionResult:
    per_chapter_cap = _raw_cap(cfg)
    total_cap = max(60_000, cfg.max_text_file_chars * 4)
    try:
        with zipfile.ZipFile(path, "r") as zf:
            xhtmls = sorted(n for n in zf.namelist() if n.lower().endswith((".xhtml", ".html", ".htm")))
            parts: list[str] = []
            total = 0
            for name in xhtmls:
                data = zf.read(name)[:per_chapter_cap]
                raw, _ = _decode_bytes(data)
                txt, _ = _extract_html_from_string(raw)
                if txt:
                    parts.append(txt)
                    total += len(txt)
                    if total >= total_cap:
                        break
        full = "\n\n".join(parts)
        return ExtractionResult(ok=True, text=full, extractor="EPUB (stdlib)", summary=f"EPUB ({len(xhtmls)} rozdz.), {len(full)} zn.")
    except Exception as exc:
        return ExtractionResult(ok=False, error=f"Nie udało się odczytać EPUB '{path.name}': {exc}")


def _extract_eml(path: Path, cfg: FilesAndLimitsConfig) -> ExtractionResult:
    raw, was_cut = _read_bytes_capped(path, _raw_cap(cfg))
    msg = email.message_from_bytes(raw, policy=email_policy.default)
    headers = [f"{k}: {msg.get(k)}" for k in ("From", "To", "Cc", "Date", "Subject") if msg.get(k)]

    body_text = ""
    html_text = ""
    attachments: list[str] = []
    if msg.is_multipart():
        for part in msg.walk():
            disp = str(part.get_content_disposition() or "")
            fname = part.get_filename()
            if fname or disp == "attachment":
                attachments.append(fname or "(załącznik)")
                continue
            ctype = part.get_content_type()
            if ctype == "text/plain" and not body_text:
                body_text = part.get_content()
            elif ctype == "text/html" and not html_text:
                html_text = part.get_content()
    else:
        if msg.get_content_type() == "text/html":
            html_text = msg.get_content()
        else:
            body_text = str(msg.get_content())

    if not body_text and html_text:
        body_text, _ = _extract_html_from_string(html_text)
    if attachments:
        headers.append(f"Załączniki: {', '.join(attachments)}")
    full = "\n".join(headers) + "\n\n" + _clean_whitespace(str(body_text))
    return ExtractionResult(ok=True, text=full.strip(), extractor="EML (stdlib)", summary=f"EML, {len(full)} zn.", was_truncated=was_cut)


def _extract_msg(path: Path) -> ExtractionResult:
    try:
        import extract_msg

        m = extract_msg.Message(str(path))
        try:
            headers = [
                f"From: {m.sender}" if m.sender else "",
                f"To: {m.to}" if m.to else "",
                f"Date: {m.date}" if m.date else "",
                f"Subject: {m.subject}" if m.subject else "",
            ]
            body = m.body or ""
            if not body and m.htmlBody:
                hraw = m.htmlBody.decode("utf-8", errors="replace") if isinstance(m.htmlBody, bytes) else str(m.htmlBody)
                body, _ = _extract_html_from_string(hraw)
            full = "\n".join(h for h in headers if h) + "\n\n" + _clean_whitespace(body)
            return ExtractionResult(ok=True, text=full.strip(), extractor="extract-msg", summary=f"MSG, {len(full)} zn.")
        finally:
            m.close()
    except ImportError:
        return ExtractionResult(ok=False, error=f"Format .msg ('{path.name}') wymaga biblioteki: pip install extract-msg")
    except Exception as exc:
        return ExtractionResult(ok=False, error=f"Nie udało się odczytać pliku .msg '{path.name}': {exc}")


def _extract_rtf(path: Path, cfg: FilesAndLimitsConfig) -> ExtractionResult:
    raw, was_cut = _read_bytes_capped(path, _raw_cap(cfg))
    s, enc = _decode_bytes(raw, "cp1250")
    try:
        from striprtf.striprtf import rtf_to_text

        txt = _clean_whitespace(rtf_to_text(s))
        return ExtractionResult(ok=True, text=txt, extractor="striprtf", summary=f"RTF, {len(txt)} zn.", was_truncated=was_cut)
    except ImportError:
        pass
    except Exception:
        pass

    s = re.sub(r"\{\\(?:fonttbl|colortbl|stylesheet|info|\*\\[^}]+)[^{}]*(?:\{[^{}]*\}[^{}]*)*\}", "", s)
    s = re.sub(r"\\(?:par|line)\b ?", "\n", s)
    s = re.sub(r"\\tab\b ?", "\t", s)
    s = re.sub(r"\\'([0-9a-fA-F]{2})", lambda m: bytes.fromhex(m.group(1)).decode("cp1250", errors="replace"), s)
    s = re.sub(r"\\[a-zA-Z]+-?\d* ?", "", s)
    s = s.replace("{", "").replace("}", "").replace("\\", "")
    txt = _clean_whitespace(s)
    return ExtractionResult(ok=True, text=txt, extractor=f"RTF (stdlib, {enc})", summary=f"RTF, {len(txt)} zn.", was_truncated=was_cut)


def _extract_csv(path: Path, cfg: FilesAndLimitsConfig) -> ExtractionResult:
    max_rows = max(1, cfg.max_table_rows)
    max_cols = max(1, cfg.max_table_cols)
    raw, was_cut = _read_bytes_capped(path, _raw_cap(cfg))
    s, enc = _decode_bytes(raw)
    delim = "\t" if path.suffix.lower() == ".tsv" else ","
    if path.suffix.lower() != ".tsv":
        try:
            dialect = csv.Sniffer().sniff(s[:8192], delimiters=";,\t|")
            delim = dialect.delimiter
        except Exception:
            if s[:4096].count(";") > s[:4096].count(","):
                delim = ";"
    reader = csv.reader(io.StringIO(s), delimiter=delim)
    rows: list[str] = []
    total_rows = 0
    truncated = was_cut
    for row in reader:
        total_rows += 1
        if total_rows <= max_rows:
            rows.append(" | ".join(c.replace("\n", " ").strip() for c in row[:max_cols]))
        else:
            truncated = True
    if total_rows > max_rows:
        rows.append(f"...(pokazano {max_rows} z {total_rows} wierszy)")
    txt = "\n".join(rows)
    return ExtractionResult(
        ok=True,
        text=txt,
        extractor=f"CSV (sep={delim!r}, {enc})",
        summary=f"CSV ({total_rows} w.), {len(txt)} zn.",
        was_truncated=truncated,
    )


def _extract_ipynb(path: Path, cfg: FilesAndLimitsConfig) -> ExtractionResult:
    raw, was_cut = _read_bytes_capped(path, _raw_cap(cfg))
    s, _ = _decode_bytes(raw)
    nb = json.loads(s)
    cells = nb.get("cells", [])
    lang = nb.get("metadata", {}).get("kernelspec", {}).get("language", "python")
    parts: list[str] = []
    for idx, c in enumerate(cells[:80], start=1):
        ctype = c.get("cell_type", "")
        src = "".join(c.get("source", [])) if isinstance(c.get("source"), list) else str(c.get("source", ""))
        if not src.strip():
            continue
        if ctype == "markdown":
            parts.append(f"[Komórka {idx} - markdown]\n{src.strip()}")
        elif ctype == "code":
            block = f"[Komórka {idx} - kod]\n```{lang}\n{src.rstrip()}\n```"
            outs = c.get("outputs", [])
            out_txt: list[str] = []
            for o in outs[:3]:
                if "text" in o:
                    t = "".join(o["text"]) if isinstance(o["text"], list) else str(o["text"])
                    out_txt.append(t[:400])
                elif "data" in o and "text/plain" in o["data"]:
                    tp = o["data"]["text/plain"]
                    out_txt.append(("".join(tp) if isinstance(tp, list) else str(tp))[:400])
            if out_txt:
                block += "\nWynik:\n" + "\n".join(out_txt).strip()
            parts.append(block)
    txt = "\n\n".join(parts)
    return ExtractionResult(ok=True, text=txt, extractor="Jupyter ipynb", summary=f"IPYNB ({len(cells)} kom.), {len(txt)} zn.", was_truncated=was_cut)


def _extract_sqlite(path: Path) -> ExtractionResult:
    uri = f"file:{urllib.parse.quote(path.as_posix())}?mode=ro"
    conn = sqlite3.connect(uri, uri=True)
    try:
        cur = conn.cursor()
        cur.execute("SELECT type, name, sql FROM sqlite_master WHERE name NOT LIKE 'sqlite_%' ORDER BY type, name")
        objects = cur.fetchall()
        parts: list[str] = [f"Baza SQLite: {path.name} ({len(objects)} obiektów schematu)"]
        for otype, name, sql in objects[:20]:
            parts.append(f"\n### {otype.upper()}: {name}\n{sql or ''}")
            if otype == "table":
                safe = name.replace('"', '""')
                try:
                    cnt = cur.execute(f'SELECT COUNT(*) FROM "{safe}"').fetchone()[0]
                    parts.append(f"Liczba wierszy: {cnt}")
                    rows = cur.execute(f'SELECT * FROM "{safe}" LIMIT 5').fetchall()
                    cols = [d[0] for d in (cur.description or [])]
                    if cols:
                        parts.append(" | ".join(cols))
                    for r in rows:
                        parts.append(" | ".join(str(x)[:60] for x in r))
                except Exception as exc:
                    parts.append(f"(błąd odczytu tabeli: {exc})")
        txt = "\n".join(parts)
        return ExtractionResult(ok=True, text=txt, extractor="sqlite3 (ro)", summary=f"SQLite ({len(objects)} ob.), {len(txt)} zn.")
    finally:
        conn.close()


def _extract_archive(path: Path, cfg: FilesAndLimitsConfig) -> ExtractionResult:
    max_entries = max(1, cfg.max_archive_entries)
    ext = path.suffix.lower()
    lines: list[str] = [f"Archiwum: {path.name}"]
    if ext == ".zip":
        with zipfile.ZipFile(path, "r") as zf:
            infos = zf.infolist()
            lines.append(f"Liczba wpisów: {len(infos)}")
            for info in infos[:max_entries]:
                lines.append(f"- {info.filename} ({_format_size(info.file_size)})")
            if len(infos) > max_entries:
                lines.append(f"...(więcej wpisów: {len(infos) - max_entries})")
            previewed = 0
            for info in infos:
                if info.is_dir() or info.file_size == 0 or info.file_size > 24_000:
                    continue
                low = Path(info.filename).name.lower()
                if low.startswith("readme") or Path(low).suffix in (".txt", ".md"):
                    with zf.open(info, "r") as fh:
                        data = fh.read(min(8_000, _raw_cap(cfg)))
                    if not _looks_binary(data[:1024]):
                        ptxt, _ = _decode_bytes(data)
                        lines.append(f"\n--- Podgląd `{info.filename}` ---\n{ptxt.strip()}")
                        previewed += 1
                        if previewed >= 2:
                            break
        txt = "\n".join(lines)
        return ExtractionResult(ok=True, text=txt, extractor="ZIP (stdlib)", summary=f"ZIP ({len(infos)} wpisów), {len(txt)} zn.")

    try:
        with tarfile.open(path, "r:*") as tf:
            members = tf.getmembers()
            lines.append(f"Liczba wpisów: {len(members)}")
            for m in members[:max_entries]:
                lines.append(f"- {m.name} ({_format_size(m.size)})")
            if len(members) > max_entries:
                lines.append(f"...(więcej wpisów: {len(members) - max_entries})")
        txt = "\n".join(lines)
        return ExtractionResult(ok=True, text=txt, extractor="TAR (stdlib)", summary=f"TAR ({len(members)} wpisów), {len(txt)} zn.")
    except tarfile.TarError:
        import gzip

        with gzip.open(path, "rb") as gz:
            data = gz.read(_raw_cap(cfg))
        if _looks_binary(data[:4096]):
            return ExtractionResult(ok=False, error=f"Plik '{path.name}' to skompresowane archiwum binarne (nie-tekstowe).")
        ptxt, enc = _decode_bytes(data)
        return ExtractionResult(ok=True, text=ptxt, extractor=f"GZIP ({enc})", summary=f"GZIP, {len(ptxt)} zn.")


def _extract_subtitles(path: Path, cfg: FilesAndLimitsConfig) -> ExtractionResult:
    raw, was_cut = _read_bytes_capped(path, _raw_cap(cfg))
    s, enc = _decode_bytes(raw)
    out: list[str] = []
    for ln in s.replace("\r\n", "\n").split("\n"):
        st = ln.strip()
        if not st or st.upper() == "WEBVTT":
            continue
        if _SRT_INDEX_RE.match(st) or _SRT_TIME_RE.match(st) or _VTT_TIME_RE.match(st):
            continue
        clean = re.sub(r"<[^>]+>", "", st)
        if clean:
            out.append(clean)
    txt = "\n".join(out)
    return ExtractionResult(ok=True, text=txt, extractor=f"Napisy ({enc})", summary=f"Napisy, {len(txt)} zn.", was_truncated=was_cut)


def _extract_calendar_or_vcard(path: Path, cfg: FilesAndLimitsConfig) -> ExtractionResult:
    raw, was_cut = _read_bytes_capped(path, _raw_cap(cfg))
    s, enc = _decode_bytes(raw)
    unfolded = re.sub(r"\r?\n[ \t]", "", s)
    keep_prefixes = (
        "BEGIN:VEVENT", "END:VEVENT", "SUMMARY", "DTSTART", "DTEND", "LOCATION", "DESCRIPTION", "ORGANIZER",
        "BEGIN:VCARD", "END:VCARD", "FN", "N:", "TEL", "EMAIL", "ORG", "TITLE", "ADR", "NOTE",
    )
    lines = [ln.strip() for ln in unfolded.splitlines() if ln.strip().upper().startswith(keep_prefixes)]
    txt = "\n".join(lines) if lines else unfolded.strip()
    return ExtractionResult(ok=True, text=txt, extractor=f"{path.suffix.upper()} ({enc})", summary=f"{path.suffix.upper()}, {len(txt)} zn.", was_truncated=was_cut)


def _extract_tabular_binary(path: Path, cfg: FilesAndLimitsConfig) -> ExtractionResult:
    max_rows = min(max(1, cfg.max_table_rows), 100)
    try:
        import pandas as pd

        df = pd.read_parquet(path) if path.suffix.lower() == ".parquet" else pd.read_feather(path)
        info = f"Kolumny ({len(df.columns)}): {', '.join(str(c) for c in df.columns)}\nWierszy: {len(df)}\n\n"
        txt = info + df.head(max_rows).to_string(index=False)
        return ExtractionResult(
            ok=True,
            text=txt,
            extractor="pandas",
            summary=f"{path.suffix.upper()} ({len(df)} w.), {len(txt)} zn.",
            was_truncated=len(df) > max_rows,
        )
    except ImportError:
        return ExtractionResult(ok=False, error=f"Format {path.suffix} wymaga: pip install pandas pyarrow")
    except Exception as exc:
        return ExtractionResult(ok=False, error=f"Nie udało się odczytać '{path.name}': {exc}")


def _extract_plain_text(path: Path, cfg: FilesAndLimitsConfig) -> ExtractionResult:
    raw, was_cut = _read_bytes_capped(path, _raw_cap(cfg))
    if _looks_binary(raw[:4096]):
        return ExtractionResult(
            ok=False,
            error=f"Plik '{path.name}' wygląda na binarny (nieobsługiwany format).",
        )
    txt, enc = _decode_bytes(raw)
    if path.suffix.lower() == ".json":
        try:
            obj = json.loads(txt)
            txt = json.dumps(obj, ensure_ascii=False, indent=2)
        except Exception:
            pass
    return ExtractionResult(
        ok=True,
        text=txt.strip(),
        extractor=f"text ({enc})",
        summary=f"Tekst {enc}, {len(txt)} zn.",
        was_truncated=was_cut,
    )


def extract_file(path: Path, limits: FilesAndLimitsConfig | None = None) -> ExtractionResult:
    """Uniwersalny ekstraktor plików do tekstu (lub obrazów dla skanów PDF)."""
    if not path.is_file():
        return ExtractionResult(ok=False, error=f"Plik nie istnieje:\n{path}")

    cfg = limits or FilesAndLimitsConfig()
    ext = path.suffix.lower()
    try:
        if ext in (".html", ".htm", ".xhtml", ".mht", ".mhtml"):
            return _extract_html_file(path, cfg)
        if ext == ".pdf":
            return _extract_pdf(path, cfg)
        if ext == ".docx":
            return _extract_docx(path)
        if ext == ".doc":
            return _extract_doc_legacy(path, cfg)
        if ext in (".xlsx", ".xlsm"):
            return _extract_xlsx(path, cfg)
        if ext == ".xls":
            return _extract_xls(path, cfg)
        if ext == ".pptx":
            return _extract_pptx(path)
        if ext in (".odt", ".ods", ".odp"):
            return _extract_opendoc(path)
        if ext == ".epub":
            return _extract_epub(path, cfg)
        if ext == ".eml":
            return _extract_eml(path, cfg)
        if ext == ".msg":
            return _extract_msg(path)
        if ext == ".rtf":
            return _extract_rtf(path, cfg)
        if ext in (".csv", ".tsv"):
            return _extract_csv(path, cfg)
        if ext == ".ipynb":
            return _extract_ipynb(path, cfg)
        if ext in (".sqlite", ".sqlite3", ".db"):
            return _extract_sqlite(path)
        if ext in (".zip", ".tar", ".tgz", ".gz"):
            return _extract_archive(path, cfg)
        if ext in (".srt", ".vtt", ".sub"):
            return _extract_subtitles(path, cfg)
        if ext in (".ics", ".vcf"):
            return _extract_calendar_or_vcard(path, cfg)
        if ext in (".parquet", ".feather"):
            return _extract_tabular_binary(path, cfg)
        return _extract_plain_text(path, cfg)
    except Exception as exc:
        return ExtractionResult(ok=False, error=f"Błąd odczytu pliku '{path.name}': {exc}")