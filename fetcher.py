"""Small, polite website fetcher used by enrich.py.

- Plain HTTP(S) first (httpx), bounded by timeout, redirect count and response size.
- Only http/https URLs, only HTML responses, robots.txt respected.
- Optional Playwright fallback for pages that only render with JavaScript
  (install with: pip install -r requirements-browser.txt; python -m playwright install chromium).
- Honours HTTP(S)_PROXY / NO_PROXY environment variables (httpx and the browser).
"""
import asyncio, os, re, ssl
from dataclasses import dataclass, field
from urllib.parse import urljoin, urlparse
from urllib.robotparser import RobotFileParser

import httpx
from bs4 import BeautifulSoup

USER_AGENT = "Mozilla/5.0 (compatible; my-crawler/1.0; business contact enrichment)"
ROBOTS_AGENT = "my-crawler"
HTML_TYPES = ("text/html", "application/xhtml+xml")


def _ssl_context():
    """Use the operating system's certificate store when truststore is installed. It completes
    certificate chains the way browsers do (e.g. sites that omit an intermediate certificate)."""
    try:
        import truststore
        return truststore.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    except ImportError:
        return True


def describe(exc):
    """Short, readable status for a transport error."""
    msg = str(exc)
    for needle, label in (("getaddrinfo", "domain not found"), ("Name or service not known", "domain not found"),
                          ("CERTIFICATE_VERIFY_FAILED", "ssl certificate error"), ("SSL", "ssl error"),
                          ("refused", "connection refused"), ("10061", "connection refused")):
        if needle in msg:
            return label
    return {"ConnectError": "connection failed", "ProxyError": "proxy error",
            "RemoteProtocolError": "server closed connection"}.get(type(exc).__name__, type(exc).__name__)


class FetchError(Exception):
    """A page could not be fetched; str(e) is a short status for the output CSV."""


@dataclass
class Page:
    url: str
    html: str
    title: str = ""
    description: str = ""
    text: str = ""
    headings: list = field(default_factory=list)
    internal: list = field(default_factory=list)   # (absolute url, link text)
    external: list = field(default_factory=list)   # absolute urls
    mailto: list = field(default_factory=list)
    rendered: bool = False
    js_needed: bool = False      # looked JavaScript-rendered but no browser was used


def host_key(url):
    return re.sub(r"^www\d?\.", "", urlparse(url).hostname or "")


def parse_page(url, html, rendered=False):
    soup = BeautifulSoup(html, "html.parser")
    title = soup.title.get_text(" ", strip=True) if soup.title else ""
    meta = soup.find("meta", attrs={"name": re.compile("^description$", re.I)})
    desc = (meta.get("content") or "").strip() if meta else ""
    headings = [h.get_text(" ", strip=True) for h in soup.find_all(["h1", "h2", "h3", "h4"])]
    me = host_key(url)
    internal, external, mailto = [], [], []
    for a in soup.find_all("a", href=True):
        href = a["href"].strip()
        if href.lower().startswith("mailto:"):
            addr = href[7:].split("?")[0].strip()
            if addr and addr not in mailto:
                mailto.append(addr)
            continue
        absu = urljoin(url, href)
        if urlparse(absu).scheme not in ("http", "https"):
            continue
        if host_key(absu) == me:
            internal.append((absu.split("#")[0], a.get_text(" ", strip=True)))
        else:
            external.append(absu)
    for t in soup(["script", "style", "noscript", "template"]):
        t.decompose()
    text = re.sub(r"[ \t\r\f\v]+", " ", soup.get_text("\n", strip=True))
    return Page(url, html, title, desc, text, headings, internal, external, mailto, rendered)


def needs_browser(page, raw_html):
    """Little visible text but scripts present: probably a JavaScript-rendered site."""
    return len(page.text) < 200 and "<script" in raw_html.lower()


class Fetcher:
    def __init__(self, timeout=15.0, max_bytes=2_000_000, retries=1, max_redirects=5,
                 respect_robots=True, browser="auto"):
        self.timeout, self.max_bytes, self.retries = timeout, max_bytes, retries
        self.respect_robots, self.browser_mode = respect_robots, browser
        self.client = httpx.AsyncClient(
            follow_redirects=True, max_redirects=max_redirects, trust_env=True, verify=_ssl_context(),
            timeout=httpx.Timeout(timeout, connect=min(timeout, 10.0)),
            headers={"User-Agent": USER_AGENT, "Accept": "text/html,application/xhtml+xml;q=0.9,*/*;q=0.5"},
            event_hooks={"request": [self._check_scheme]})
        self._robots, self._robots_lock = {}, asyncio.Lock()
        self._pw = self._browser = None
        self._browser_lock = asyncio.Lock()
        self.browser_available = None   # decided on first use

    async def _check_scheme(self, request):
        if request.url.scheme not in ("http", "https"):
            raise FetchError(f"blocked non-http redirect ({request.url.scheme})")

    async def close(self):
        await self.client.aclose()
        if self._browser:
            await self._browser.close()
        if self._pw:
            await self._pw.stop()

    async def __aenter__(self):
        return self

    async def __aexit__(self, *exc):
        await self.close()

    # ---------- robots.txt ----------
    async def allowed(self, url):
        if not self.respect_robots:
            return True
        p = urlparse(url)
        root = f"{p.scheme}://{p.netloc}"
        async with self._robots_lock:
            rp = self._robots.get(root)
            if rp is None:
                rp = RobotFileParser()
                try:
                    r = await self.client.get(root + "/robots.txt", timeout=min(self.timeout, 8.0))
                    lines = r.text.splitlines() if r.status_code == 200 and len(r.content) < 500_000 else []
                except Exception:
                    lines = []          # unreachable robots.txt: treat as allowed
                rp.parse(lines)
                self._robots[root] = rp
        return rp.can_fetch(ROBOTS_AGENT, url)

    # ---------- plain HTTP ----------
    async def _get_html(self, url):
        last = None
        for attempt in range(self.retries + 1):
            try:
                async with self.client.stream("GET", url) as r:
                    if r.status_code >= 400:
                        last = FetchError(f"HTTP {r.status_code}")
                        if r.status_code < 500:
                            raise last
                    else:
                        ctype = r.headers.get("content-type", "").split(";")[0].strip().lower()
                        if ctype and ctype not in HTML_TYPES:
                            raise FetchError(f"not html ({ctype})")
                        chunks, size = [], 0
                        async for chunk in r.aiter_bytes():
                            size += len(chunk)
                            if size > self.max_bytes:
                                break       # keep the first max_bytes; enough for contact details
                            chunks.append(chunk)
                        body = b"".join(chunks)
                        enc = r.charset_encoding or "utf-8"
                        return str(r.url), body.decode(enc, errors="replace")
            except FetchError:
                raise
            except httpx.TooManyRedirects:
                raise FetchError("too many redirects")
            except httpx.TimeoutException:
                last = FetchError("timeout")
            except httpx.HTTPError as e:
                last = FetchError(describe(e))
            if attempt < self.retries:
                await asyncio.sleep(1.0)
        raise last or FetchError("failed")

    # ---------- optional browser ----------
    async def _ensure_browser(self):
        async with self._browser_lock:
            if self.browser_available is not None:
                return self.browser_available
            try:
                from playwright.async_api import async_playwright
                self._pw = await async_playwright().start()
                proxy = os.environ.get("HTTP_PROXY") or os.environ.get("http_proxy")
                opts = {"headless": True}
                if proxy:
                    opts["proxy"] = {"server": proxy, "bypass": os.environ.get("NO_PROXY", "")}
                self._browser = await self._pw.chromium.launch(**opts)
                self.browser_available = True
            except Exception:
                if self._pw:
                    await self._pw.stop()
                    self._pw = None
                self.browser_available = False
            return self.browser_available

    async def _render(self, url):
        ctx = await self._browser.new_context(user_agent=USER_AGENT)
        try:
            page = await ctx.new_page()
            await page.goto(url, wait_until="domcontentloaded", timeout=int(self.timeout * 2000))
            try:                     # give scripts a moment; busy sites never go fully idle
                await page.wait_for_load_state("networkidle", timeout=5000)
            except Exception:
                pass
            return page.url, await page.content()
        finally:
            await ctx.close()

    async def fetch(self, url):
        """Return a parsed Page or raise FetchError."""
        if urlparse(url).scheme not in ("http", "https"):
            raise FetchError("not an http(s) url")
        if not await self.allowed(url):
            raise FetchError("blocked by robots.txt")
        final, html = await self._get_html(url)
        page = parse_page(final, html)
        if needs_browser(page, html):
            page.js_needed = True
            if self.browser_mode != "off" and await self._ensure_browser():
                try:
                    final, html = await self._render(url)
                    page = parse_page(final, html, rendered=True)
                except Exception:
                    pass            # keep the static result (js_needed stays True)
        return page

    async def fetch_home(self, website):
        """Fetch a homepage; a bare domain is tried as https:// then http://."""
        w = website.strip()
        if re.match(r"^https?://", w, re.I):
            return await self.fetch(w)
        try:
            return await self.fetch("https://" + w)
        except FetchError as e:
            if "robots" in str(e):
                raise
            return await self.fetch("http://" + w)
