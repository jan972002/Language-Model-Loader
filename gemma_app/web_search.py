import html
import ipaddress
import json
import re
import socket
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass, field
from datetime import date
from html.parser import HTMLParser

from PyQt5.QtCore import QThread, pyqtSignal

from .config import WebSearchConfig
from .file_extractor import _META_CHARSET_RE, _decode_bytes, _extract_html_from_string
from .python_tools import _iter_fenced_blocks

_SEARCH_TAGS = {"web-search", "search", "web_search", "web:search", "internet"}
_FETCH_TAGS = {"web-fetch", "fetch", "web_fetch", "web:fetch", "read-url"}
_URL_RE = re.compile(r"https?://[^\s<>\"'\)\]]+", re.IGNORECASE)
_HTML_TAG_RE = re.compile(r"<[^>]+>")
_USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
    "AppleWebKit/537.36 (KHTML, like Gecko) "
    "Chrome/131.0.0.0 Safari/537.36"
)


@dataclass
class WebAction:
    kind: str
    target: str


@dataclass
class SearchResult:
    title: str
    url: str
    snippet: str = ""
    page_text: str = ""


@dataclass
class WebReport:
    ok: bool
    summary: str
    mode: str  # "presearch" | "tool"
    provider: str = ""
    results: list[SearchResult] = field(default_factory=list)
    formatted_for_model: str = ""
    errors: list[str] = field(default_factory=list)


def parse_web_actions(markdown_text: str) -> list[WebAction]:
    actions: list[WebAction] = []
    for info, body in _iter_fenced_blocks(markdown_text):
        stripped_info = info.strip()
        if not stripped_info:
            continue
        tag = stripped_info.split()[0].lower()
        if tag in _SEARCH_TAGS:
            queries = [
                ln.strip().lstrip("-*•").strip().strip('"').strip("'")
                for ln in body.splitlines()
                if ln.strip()
            ]
            for q in queries[:3]:
                if q:
                    actions.append(WebAction(kind="search", target=q))
        elif tag in _FETCH_TAGS:
            seen: set[str] = set()
            for m in _URL_RE.findall(body):
                u = m.rstrip(".,;:)")
                if u not in seen:
                    seen.add(u)
                    actions.append(WebAction(kind="fetch", target=u))
                if len(seen) >= 3:
                    break
    return actions


def build_web_prompt_addon(web_cfg: WebSearchConfig) -> str:
    today = date.today().isoformat()
    base = (
        f"Dzisiejsza data: {today}.\n"
        "Masz lekkie narzędzie do wyszukiwania w internecie i odczytu stron.\n"
        "- Gdy pytanie wymaga aktualnych danych, pogody, cen, newsów, wersji oprogramowania albo "
        "nie jesteś pewien faktów, użyj bloku:\n"
        "```web-search\n"
        "zapytanie do wyszukiwarki\n"
        "```\n"
        "- Aby odczytać treść konkretnej strony z wyników, użyj bloku:\n"
        "```web-fetch\n"
        "[https://przyklad.pl/artykul](https://przyklad.pl/artykul)\n"
        "```\n"
        "- Gdy otrzymasz sekcję [WYNIKI WYSZUKIWANIA W INTERNECIE], odpowiedz po polsku "
        "na jej podstawie i podaj użyte źródła (linki)."
    )
    if web_cfg.extra_instruction.strip():
        return f"{base}\n{web_cfg.extra_instruction.strip()}"
    return base


def _lang_from_region(region: str) -> str:
    r = (region or "").strip().lower()
    head = r.split("-")[0]
    if re.match(r"^[a-z]{2,3}$", head):
        return head
    return "pl"


def _is_safe_public_url(url: str) -> tuple[bool, str]:
    parsed = urllib.parse.urlparse((url or "").strip())
    if parsed.scheme not in ("http", "https"):
        return False, f"Niedozwolony protokół URL: {parsed.scheme or '(brak)'}"
    host = (parsed.hostname or "").strip().lower()
    if not host:
        return False, "Brak nazwy hosta w URL."
    if host == "localhost" or host.endswith(".local"):
        return False, f"Zablokowano lokalny adres: {host}"

    try:
        infos = socket.getaddrinfo(host, parsed.port or (443 if parsed.scheme == "https" else 80))
    except socket.gaierror as exc:
        return False, f"Nie można rozwiązać hosta '{host}': {exc}"

    if not infos:
        return False, f"Brak adresu IP dla hosta '{host}'."

    for info in infos:
        ip_str = info[4][0]
        try:
            ip = ipaddress.ip_address(ip_str)
        except ValueError:
            continue
        if (
            ip.is_private
            or ip.is_loopback
            or ip.is_link_local
            or ip.is_multicast
            or ip.is_reserved
            or ip.is_unspecified
        ):
            return False, f"Zablokowano prywatny/wewnętrzny adres IP ({ip_str}) dla '{host}'."
    return True, ""


class _SafeRedirectHandler(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        safe, reason = _is_safe_public_url(newurl)
        if not safe:
            raise urllib.error.URLError(reason)
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def _http_fetch(
    url: str,
    timeout_sec: int,
    max_bytes: int,
    data: bytes | None = None,
    headers: dict[str, str] | None = None,
    allow_private: bool = False,
) -> tuple[str, str, str]:
    if not allow_private:
        safe, reason = _is_safe_public_url(url)
        if not safe:
            raise ValueError(reason)

    hdrs = {
        "User-Agent": _USER_AGENT,
        "Accept": "text/html,application/xhtml+xml,application/json,text/plain;q=0.9,*/*;q=0.5",
        "Accept-Language": "pl-PL,pl;q=0.9,en;q=0.8",
    }
    if headers:
        hdrs.update(headers)

    req = urllib.request.Request(url, data=data, headers=hdrs, method="POST" if data is not None else "GET")
    opener = (
        urllib.request.build_opener()
        if allow_private
        else urllib.request.build_opener(_SafeRedirectHandler())
    )
    timeout = max(3, min(60, int(timeout_sec)))
    cap = max(10_000, int(max_bytes))

    with opener.open(req, timeout=timeout) as resp:
        ctype = (resp.headers.get("Content-Type") or "").lower()
        final_url = resp.geturl() or url
        raw = resp.read(cap)

    if any(bad in ctype for bad in ("image/", "video/", "audio/", "application/pdf", "application/octet-stream")):
        raise ValueError(f"Nieobsługiwany binarny typ treści: {ctype}")

    hint_cs = None
    m_hdr = re.search(r"charset=([a-zA-Z0-9_\-]+)", ctype)
    if m_hdr:
        hint_cs = m_hdr.group(1)
    else:
        m_meta = _META_CHARSET_RE.search(raw[:8192])
        if m_meta:
            hint_cs = m_meta.group(1).decode("ascii", errors="ignore")

    txt, _ = _decode_bytes(raw, hint_cs)
    return txt, ctype, final_url


def _unwrap_ddg_url(href: str) -> str:
    raw = html.unescape((href or "").strip())
    if not raw:
        return ""
    if raw.startswith("//"):
        raw = "https:" + raw
    parsed = urllib.parse.urlparse(raw)
    if "duckduckgo.com" in parsed.netloc.lower() and parsed.path.startswith("/l/"):
        qs = urllib.parse.parse_qs(parsed.query)
        if qs.get("uddg"):
            raw = qs["uddg"][0]
            parsed = urllib.parse.urlparse(raw)
    if "duckduckgo.com/y.js" in raw or "/y.js?" in raw:
        return ""
    if parsed.scheme not in ("http", "https"):
        return ""
    return raw


class _DDGHtmlParser(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.results: list[SearchResult] = []
        self._in_title_a = False
        self._title_href = ""
        self._title_buf: list[str] = []
        self._in_snippet = False
        self._snippet_depth = 0
        self._snippet_buf: list[str] = []
        self._last_valid = False

    def handle_starttag(self, tag: str, attrs) -> None:
        t = tag.lower()
        ad = dict(attrs)
        classes = set((ad.get("class") or "").split())

        if t == "a" and "result__a" in classes:
            self._in_title_a = True
            self._title_href = ad.get("href") or ""
            self._title_buf = []
            return

        if "result__snippet" in classes and not self._in_snippet:
            self._in_snippet = True
            self._snippet_depth = 1
            self._snippet_buf = []
            return

        if self._in_snippet:
            self._snippet_depth += 1

    def handle_endtag(self, tag: str) -> None:
        t = tag.lower()
        if t == "a" and self._in_title_a:
            self._in_title_a = False
            url = _unwrap_ddg_url(self._title_href)
            title = re.sub(r"\s+", " ", "".join(self._title_buf)).strip()
            if url and title:
                self.results.append(SearchResult(title=title, url=url))
                self._last_valid = True
            else:
                self._last_valid = False
            return

        if self._in_snippet:
            self._snippet_depth -= 1
            if self._snippet_depth <= 0:
                self._in_snippet = False
                if self._last_valid and self.results and not self.results[-1].snippet:
                    snip = re.sub(r"\s+", " ", "".join(self._snippet_buf)).strip()
                    self.results[-1].snippet = snip

    def handle_data(self, data: str) -> None:
        if self._in_title_a:
            self._title_buf.append(data)
        elif self._in_snippet:
            self._snippet_buf.append(data)


class _DDGLiteParser(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.results: list[SearchResult] = []
        self._in_link = False
        self._link_href = ""
        self._link_buf: list[str] = []
        self._in_snippet = False
        self._snippet_buf: list[str] = []
        self._last_valid = False

    def handle_starttag(self, tag: str, attrs) -> None:
        t = tag.lower()
        ad = dict(attrs)
        classes = set((ad.get("class") or "").split())

        if t == "a" and "result-link" in classes:
            self._in_link = True
            self._link_href = ad.get("href") or ""
            self._link_buf = []
        elif t == "td" and "result-snippet" in classes:
            self._in_snippet = True
            self._snippet_buf = []

    def handle_endtag(self, tag: str) -> None:
        t = tag.lower()
        if t == "a" and self._in_link:
            self._in_link = False
            url = _unwrap_ddg_url(self._link_href)
            title = re.sub(r"\s+", " ", "".join(self._link_buf)).strip()
            if url and title:
                self.results.append(SearchResult(title=title, url=url))
                self._last_valid = True
            else:
                self._last_valid = False
        elif t == "td" and self._in_snippet:
            self._in_snippet = False
            if self._last_valid and self.results and not self.results[-1].snippet:
                snip = re.sub(r"\s+", " ", "".join(self._snippet_buf)).strip()
                self.results[-1].snippet = snip

    def handle_data(self, data: str) -> None:
        if self._in_link:
            self._link_buf.append(data)
        elif self._in_snippet:
            self._snippet_buf.append(data)


def _search_ddg_html(query: str, cfg: WebSearchConfig) -> tuple[list[SearchResult], str]:
    params: dict[str, str] = {"q": query}
    if cfg.region.strip():
        params["kl"] = cfg.region.strip().lower()
    body = urllib.parse.urlencode(params).encode("utf-8")
    raw_html, _, _ = _http_fetch(
        "https://html.duckduckgo.com/html/",
        timeout_sec=cfg.timeout_sec,
        max_bytes=cfg.max_fetch_bytes,
        data=body,
        headers={
            "Content-Type": "application/x-www-form-urlencoded",
            "Referer": "https://html.duckduckgo.com/",
        },
    )
    parser = _DDGHtmlParser()
    parser.feed(raw_html)
    parser.close()
    if parser.results:
        return parser.results[: cfg.max_results], ""
    if "anomaly-modal" in raw_html or "cc=botnet" in raw_html or "challenge-form" in raw_html:
        return [], "DuckDuckGo HTML zwrócił weryfikację anty-bot."
    return [], ""


def _search_ddg_lite(query: str, cfg: WebSearchConfig) -> tuple[list[SearchResult], str]:
    params: dict[str, str] = {"q": query}
    if cfg.region.strip():
        params["kl"] = cfg.region.strip().lower()
    body = urllib.parse.urlencode(params).encode("utf-8")
    raw_html, _, _ = _http_fetch(
        "https://lite.duckduckgo.com/lite/",
        timeout_sec=cfg.timeout_sec,
        max_bytes=cfg.max_fetch_bytes,
        data=body,
        headers={
            "Content-Type": "application/x-www-form-urlencoded",
            "Referer": "https://lite.duckduckgo.com/",
        },
    )
    parser = _DDGLiteParser()
    parser.feed(raw_html)
    parser.close()
    if parser.results:
        return parser.results[: cfg.max_results], ""
    if "anomaly-modal" in raw_html or "cc=botnet" in raw_html:
        return [], "DuckDuckGo Lite zwrócił weryfikację anty-bot."
    return [], ""


def _search_wikipedia(query: str, cfg: WebSearchConfig) -> tuple[list[SearchResult], str]:
    lang = _lang_from_region(cfg.region)
    langs = [lang] if lang == "en" else [lang, "en"]
    for lg in langs:
        q = urllib.parse.urlencode({
            "action": "query",
            "list": "search",
            "srsearch": query,
            "srlimit": str(cfg.max_results),
            "utf8": "1",
            "format": "json",
        })
        url = f"https://{lg}.wikipedia.org/w/api.php?{q}"
        raw, _, _ = _http_fetch(url, timeout_sec=cfg.timeout_sec, max_bytes=cfg.max_fetch_bytes)
        data = json.loads(raw)
        items = data.get("query", {}).get("search", [])
        out: list[SearchResult] = []
        for it in items:
            title = str(it.get("title") or "").strip()
            if not title:
                continue
            snip = html.unescape(_HTML_TAG_RE.sub("", str(it.get("snippet") or ""))).strip()
            page_url = f"https://{lg}.wikipedia.org/wiki/{urllib.parse.quote(title.replace(' ', '_'))}"
            out.append(SearchResult(title=title, url=page_url, snippet=snip))
        if out:
            return out, lg
    return [], ""


def _search_searxng(query: str, cfg: WebSearchConfig) -> list[SearchResult]:
    base = cfg.searxng_url.strip().rstrip("/")
    if not base:
        raise ValueError("Brak adresu serwera SearXNG w ustawieniach (zakładka Internet).")
    parsed = urllib.parse.urlparse(base)
    if parsed.scheme not in ("http", "https"):
        raise ValueError("Adres SearXNG musi zaczynać się od http:// lub https://")
    lang = _lang_from_region(cfg.region)
    qs = urllib.parse.urlencode({"q": query, "format": "json", "language": lang})
    raw, _, _ = _http_fetch(
        f"{base}/search?{qs}",
        timeout_sec=cfg.timeout_sec,
        max_bytes=cfg.max_fetch_bytes,
        allow_private=True,
    )
    data = json.loads(raw)
    out: list[SearchResult] = []
    for it in data.get("results", [])[: cfg.max_results]:
        u = str(it.get("url") or "").strip()
        t = str(it.get("title") or "").strip()
        s = re.sub(r"\s+", " ", str(it.get("content") or "")).strip()
        if u and t:
            out.append(SearchResult(title=t, url=u, snippet=s))
    return out


def fetch_page_text(url: str, cfg: WebSearchConfig) -> tuple[str, str]:
    raw, ctype, final_url = _http_fetch(
        url,
        timeout_sec=cfg.timeout_sec,
        max_bytes=cfg.max_fetch_bytes,
        allow_private=False,
    )
    if "html" in ctype or raw.lstrip()[:200].lower().startswith(("<!doctype", "<html")):
        txt, _ = _extract_html_from_string(raw)
    else:
        txt = raw.strip()
    if len(txt) > cfg.max_page_chars:
        txt = txt[: max(100, cfg.max_page_chars - 30)] + "\n...[treść strony ucięta]"
    return txt, final_url


def _format_results_for_model(
    header: str,
    provider: str,
    results: list[SearchResult],
    max_total_chars: int,
    errors: list[str],
    is_tool_feedback: bool,
) -> str:
    today = date.today().isoformat()
    parts: list[str] = [f"[WYNIKI WYSZUKIWANIA W INTERNECIE · {today} · {provider}]", header]

    if results:
        for idx, r in enumerate(results, start=1):
            block = [f"{idx}. {r.title}\nURL: {r.url}"]
            if r.snippet:
                block.append(f"Opis: {r.snippet}")
            if r.page_text:
                block.append(f"Treść strony:\n{r.page_text}")
            parts.append("\n".join(block))
    else:
        parts.append("Brak wyników.")

    if errors:
        parts.append("Uwagi: " + " | ".join(errors[:3]))

    if is_tool_feedback:
        parts.append(
            "Odpowiedz teraz użytkownikowi po polsku na podstawie powyższych danych i podaj źródła (linki). "
            "Nie powtarzaj identycznego bloku ```web-search."
        )
    else:
        parts.append(
            "Wykorzystaj powyższe aktualne informacje do odpowiedzi po polsku i podaj użyte źródła (linki)."
        )

    joined = "\n\n".join(parts)
    if max_total_chars > 0 and len(joined) > max_total_chars:
        joined = joined[: max(200, max_total_chars - 40)] + "\n...[wyniki ucięto do limitu znaków]"
    return joined


def run_web_search(query: str, cfg: WebSearchConfig) -> tuple[list[SearchResult], str, list[str]]:
    q = query.strip()
    if not q:
        return [], "", ["Puste zapytanie wyszukiwania."]

    mode = (cfg.provider or "auto").strip().lower()
    errors: list[str] = []
    results: list[SearchResult] = []
    used = ""

    if mode == "searxng":
        try:
            results = _search_searxng(q, cfg)
            used = "searxng"
        except Exception as exc:
            errors.append(f"SearXNG: {exc}")
        return results, used or "searxng", errors

    if mode in ("auto", "duckduckgo"):
        try:
            res, note = _search_ddg_html(q, cfg)
            if res:
                results, used = res, "duckduckgo-html"
            elif note:
                errors.append(note)
        except Exception as exc:
            errors.append(f"DDG HTML: {exc}")

        if not results:
            try:
                res, note = _search_ddg_lite(q, cfg)
                if res:
                    results, used = res, "duckduckgo-lite"
                elif note:
                    errors.append(note)
            except Exception as exc:
                errors.append(f"DDG Lite: {exc}")

    if not results and mode in ("auto", "wikipedia"):
        try:
            res, lg = _search_wikipedia(q, cfg)
            if res:
                results, used = res, f"wikipedia-{lg}"
        except Exception as exc:
            errors.append(f"Wikipedia: {exc}")

    if results and cfg.fetch_top_pages > 0:
        for r in results[: cfg.fetch_top_pages]:
            try:
                txt, _ = fetch_page_text(r.url, cfg)
                if txt:
                    r.page_text = txt
            except Exception as exc:
                errors.append(f"Fetch {r.url}: {exc}")

    return results, used or mode, errors


def execute_web_actions(
    actions: list[WebAction],
    cfg: WebSearchConfig,
    mode: str = "tool",
) -> WebReport:
    all_results: list[SearchResult] = []
    seen_urls: set[str] = set()
    providers: list[str] = []
    errors: list[str] = []
    headers_desc: list[str] = []

    for act in actions:
        if act.kind == "search":
            headers_desc.append(f"Zapytanie: {act.target}")
            res, used, errs = run_web_search(act.target, cfg)
            if used and used not in providers:
                providers.append(used)
            errors.extend(errs)
            for item in res:
                if item.url not in seen_urls:
                    seen_urls.add(item.url)
                    all_results.append(item)
        elif act.kind == "fetch":
            headers_desc.append(f"Strona: {act.target}")
            try:
                txt, final_url = fetch_page_text(act.target, cfg)
                if "fetch" not in providers:
                    providers.append("fetch")
                all_results.append(SearchResult(title=final_url, url=final_url, page_text=txt))
            except Exception as exc:
                errors.append(f"Odczyt {act.target}: {exc}")

    prov_label = ", ".join(providers) if providers else (cfg.provider or "auto")
    ok = bool(all_results) or not errors
    if all_results:
        summary = f"Znaleziono źródeł: {len(all_results)} ({prov_label})"
    elif errors:
        summary = f"Błąd wyszukiwania ({prov_label}): {errors[0]}"
    else:
        summary = f"Brak wyników w sieci ({prov_label})"

    formatted = _format_results_for_model(
        header=" | ".join(headers_desc),
        provider=prov_label,
        results=all_results,
        max_total_chars=cfg.max_total_chars,
        errors=errors,
        is_tool_feedback=(mode == "tool"),
    )
    return WebReport(
        ok=ok,
        summary=summary,
        mode=mode,
        provider=prov_label,
        results=all_results,
        formatted_for_model=formatted,
        errors=errors,
    )


class WebSearchWorker(QThread):

    finished_report = pyqtSignal(object)
    log_line = pyqtSignal(str)

    def __init__(
        self,
        actions: list[WebAction],
        web_cfg: WebSearchConfig,
        mode: str = "tool",
        parent=None,
    ) -> None:
        super().__init__(parent)
        self._actions = list(actions)
        self._web_cfg = web_cfg
        self._mode = mode
        self._cancelled = False

    def stop(self) -> None:
        self._cancelled = True

    def run(self) -> None:
        if self._cancelled:
            return
        desc = ", ".join(f"{a.kind}:{a.target}" for a in self._actions)
        self.log_line.emit(f"[web] Start ({self._mode}): {desc}\n")
        report = execute_web_actions(self._actions, self._web_cfg, mode=self._mode)
        if self._cancelled:
            return
        self.log_line.emit(f"[web] {report.summary}\n")
        if report.errors:
            for e in report.errors:
                self.log_line.emit(f"[web] Uwaga/błąd: {e}\n")
        self.finished_report.emit(report)