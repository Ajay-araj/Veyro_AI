"""Find the email address to send a job application to.

In order:
1. an address written in the job listing itself ("listing");
2. an address the company publishes on its own website ("website");
3. nothing certain: common addresses at the company's domain are returned as
   suggestions only ("guess"). They are never filled in automatically, because
   a resume must not go to an address nobody has confirmed.

Only public company pages are read, and only the company's name is looked up.
"""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
import html
import ipaddress
import logging
import re
import socket
import threading
import time
from typing import Dict, List, Optional, Tuple
from urllib.parse import unquote, urljoin, urlparse

from pydantic import BaseModel, Field
import requests

logger = logging.getLogger("veyro.contact_finder")

_DIRECTORY_URL = "https://autocomplete.clearbit.com/v1/companies/suggest"
_PATHS = ("/careers", "/contact", "/contact-us")
_MAX_PAGES = 6
# Links on the home page that lead to contact or job pages.
_LINK = re.compile(r"""href=["']([^"'#]*(?:contact|career|jobs|join-us|work-with)[^"'#]*)["']""", re.I)
_TIMEOUT = 5.0
_MAX_BYTES = 600_000
_CACHE_SECONDS = 24 * 3600
_HEADERS = {"User-Agent": "Mozilla/5.0 (compatible; VeyroAI/1.0)", "Accept": "text/html"}

_EMAIL = re.compile(r"[a-z0-9][a-z0-9._%+-]*@[a-z0-9-]+(?:\.[a-z0-9-]+)*\.[a-z]{2,}", re.I)
_HIRING = ("career", "job", "hr", "recruit", "talent", "hiring", "resume", "cv", "people", "humanresource")
_GENERAL = ("info", "contact", "hello", "office", "admin", "enquir", "inquir", "mail")
# Real addresses, but not for applications.
_UNSUITABLE = (
    "noreply", "no-reply", "donotreply", "accommodat", "accessib", "privacy", "dpo", "gdpr", "abuse",
    "legal", "press", "media", "investor", "fraud", "security", "complian", "grievance", "unsubscribe",
    "webmaster", "example", "yourname", "sentry",
)
_FILE_ENDINGS = (".png", ".jpg", ".jpeg", ".gif", ".svg", ".webp", ".css", ".js")
_COMPANY_SUFFIX = re.compile(
    r"\b(private|pvt|limited|ltd|llp|llc|inc|incorporated|corp|corporation|co|company|plc|gmbh|india)\b\.?", re.I
)

_cache: Dict[str, Tuple[float, "ContactSuggestion"]] = {}
_cache_lock = threading.Lock()


class ContactSuggestion(BaseModel):
    """Where to send an application, and how that address was found."""

    email: Optional[str] = None
    source: str = "none"  # "listing" | "website" | "guess" | "none"
    website: Optional[str] = None
    # Unconfirmed addresses the person may choose to try.
    suggestions: List[str] = Field(default_factory=list)


def _rank(address: str) -> int:
    local = address.split("@")[0].lower()
    if any(re.search(rf"(?:^|[._-]){word}", local) for word in _HIRING):
        return 0
    return 2 if any(local.startswith(word) for word in _GENERAL) else 1


def pick_emails(text: str) -> List[str]:
    """Usable addresses in a text, hiring addresses first."""
    found: List[str] = []
    for match in _EMAIL.findall(unquote(html.unescape(text or ""))):
        address = match.strip(".").lower()
        if address.endswith(_FILE_ENDINGS) or any(word in address for word in _UNSUITABLE):
            continue
        if address not in found:
            found.append(address)
    return sorted(found, key=_rank)


def _normal(name: str) -> str:
    return re.sub(r"[^a-z0-9]+", "", _COMPANY_SUFFIX.sub(" ", (name or "").lower()))


def _is_public_host(host: str) -> bool:
    """True if the host resolves only to public addresses (never our own network)."""
    try:
        infos = socket.getaddrinfo(host, 443, proto=socket.IPPROTO_TCP)
    except (OSError, UnicodeError):
        return False
    return bool(infos) and all(ipaddress.ip_address(info[4][0]).is_global for info in infos)


def _on_domain(host: str, domain: str) -> bool:
    return host == domain or host.endswith("." + domain)


def _fetch(url: str, domain: str) -> str:
    """A company page's HTML, following redirects only within the company's domain."""
    for _ in range(4):
        parsed = urlparse(url)
        host = (parsed.hostname or "").lower()
        if parsed.scheme != "https" or not _on_domain(host, domain) or not _is_public_host(host):
            return ""
        try:
            with requests.get(
                url, headers=_HEADERS, timeout=_TIMEOUT, allow_redirects=False, stream=True
            ) as resp:
                if resp.is_redirect:
                    url = urljoin(url, resp.headers.get("location", ""))
                    continue
                if resp.status_code != 200 or "html" not in resp.headers.get("content-type", "").lower():
                    return ""
                body = b""
                for chunk in resp.iter_content(32_768):
                    body += chunk
                    if len(body) >= _MAX_BYTES:
                        break
                return body.decode(resp.encoding or "utf-8", errors="replace")
        except (requests.RequestException, LookupError):
            return ""
    return ""


_PARKED = re.compile(r"for sale|buy this domain|domain (?:is )?parked|parkingcrew|sedo|hugedomains", re.I)
_TITLE = re.compile(r"<title[^>]*>(.*?)</title>", re.I | re.S)


def _guessed_domain(company: str) -> Optional[str]:
    """The company's site at its own name (acmefoods.com, .in or .co.in), if that
    site's title names the company. Used when the directory has no answer."""
    wanted = _normal(company)
    words = [w for w in re.findall(r"[a-z0-9]+", _COMPANY_SUFFIX.sub(" ", company.lower())) if len(w) > 1]
    if len(wanted) < 4 or not words:
        return None
    for domain in (f"{wanted}.com", f"{wanted}.in", f"{wanted}.co.in"):
        page = _fetch(f"https://{domain}/", domain) or _fetch(f"https://www.{domain}/", domain)
        title = _TITLE.search(page or "")
        heading = html.unescape(title.group(1)).lower() if title else ""
        if heading and not _PARKED.search(page[:20_000]) and all(w in heading for w in words):
            return domain
    return None


def _company_domain(company: str) -> Optional[str]:
    """The company's website, only when exactly one listed company has this name."""
    wanted = _normal(company)
    if len(wanted) < 3:
        return None
    try:
        resp = requests.get(_DIRECTORY_URL, params={"query": company.strip()[:100]}, timeout=_TIMEOUT)
        entries = resp.json() if resp.status_code == 200 else []
        if resp.status_code != 200:
            logger.warning("Company directory answered HTTP %s; trying the company's own name.", resp.status_code)
    except (requests.RequestException, ValueError) as exc:
        logger.warning("Company directory unreachable (%s); trying the company's own name.", type(exc).__name__)
        entries = []
    if not isinstance(entries, list):
        entries = []
    domains = [
        str(e.get("domain") or "").lower()
        for e in entries
        if isinstance(e, dict) and _normal(str(e.get("name") or "")) == wanted and e.get("domain")
    ]
    if len(domains) > 1:
        # Several companies share the name: trust only one whose address is the name itself.
        domains = [d for d in domains if d.split(".")[0] == wanted]
        return domains[0] if len(domains) == 1 else None
    return domains[0] if domains else _guessed_domain(company)


def _from_website(company: str) -> ContactSuggestion:
    domain = _company_domain(company)
    if not domain:
        logger.info("No website found for this company.")
        return ContactSuggestion()
    base = f"https://{domain}"
    home = _fetch(f"{base}/", domain)
    if not home:
        base = f"https://www.{domain}"
        home = _fetch(f"{base}/", domain)
    links = [urljoin(f"{base}/", html.unescape(link)) for link in _LINK.findall(home)]
    links = [u for u in links if _on_domain((urlparse(u).hostname or "").lower(), domain)]
    urls = list(dict.fromkeys(links + [f"{base}{path}" for path in _PATHS]))[:_MAX_PAGES]
    with ThreadPoolExecutor(max_workers=_MAX_PAGES) as pool:
        pages = [home, *pool.map(lambda url: _fetch(url, domain), urls)]
    # Only the company's own hiring or general addresses: not its web designer's,
    # and not a named person's or another department's.
    published = [
        e for e in pick_emails(" ".join(pages))
        if _on_domain(e.split("@")[1], domain) and _rank(e) != 1
    ]
    if published:
        return ContactSuggestion(
            email=published[0], source="website", website=domain, suggestions=published[1:4]
        )
    return ContactSuggestion(
        source="guess", website=domain, suggestions=[f"{box}@{domain}" for box in ("careers", "hr", "info")]
    )


def find_contact(company: Optional[str], description: str) -> ContactSuggestion:
    """The best address for applying to a job; see the module notes for the order."""
    listed = pick_emails(description)
    if listed:
        return ContactSuggestion(email=listed[0], source="listing", suggestions=listed[1:4])
    key = _normal(company or "")
    if not key:
        return ContactSuggestion()
    with _cache_lock:
        hit = _cache.get(key)
        if hit and time.monotonic() - hit[0] < _CACHE_SECONDS:
            return hit[1]
    try:
        result = _from_website(company or "")
    except Exception as exc:  # a lookup must never stop someone applying
        logger.warning("Contact lookup failed (%s).", type(exc).__name__)
        return ContactSuggestion()
    with _cache_lock:
        if len(_cache) >= 500:
            _cache.clear()
        _cache[key] = (time.monotonic(), result)
    return result
