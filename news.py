"""Read news feeds and article texts. Everything here is free: no Claude API calls."""
import re
import time
import xml.etree.ElementTree as ET
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from email.utils import parsedate_to_datetime
from html import unescape
from html.parser import HTMLParser
from urllib.parse import parse_qsl, urlencode, urljoin, urlsplit

import requests

NAME = "cloudberry-autopilot"
AGENT = {"User-Agent": f"{NAME}/1.0 (RSS reader)"}
ROBOTS = (NAME, "claudebot", "claude-user", "anthropic-ai")     # the text goes to Claude, so its blocks count too
MAX_BYTES = 10_000_000
MIN_WORDS, MAX_WORDS = 80, 2000
MAX_DELAY = 30          # seconds; a site that asks for longer pauses is skipped


class Unreadable(Exception):
    """This page may not or cannot be read. The message says why."""


# --- web addresses ---------------------------------------------------------------------------------

def _split(url):
    try:
        return urlsplit(str(url).strip())
    except ValueError:
        return urlsplit("")


def host(url):
    try:
        return (_split(url).hostname or "").rstrip(".")
    except ValueError:
        return ""


def key(url):
    """The page an address points to, without language and tracking parameters."""
    p = _split(url)
    query = [(k, v) for k, v in parse_qsl(p.query, keep_blank_values=True)
             if k not in ("hl", "gclid", "fbclid") and not k.startswith(("utm_", "at_"))]
    return host(url).removeprefix("www.") + p.path.rstrip("/") + ("?" + urlencode(query) if query else "")


def on_site(url, site):
    """True for the site itself or its subdomain over https, never for a look-alike."""
    return _split(url).scheme == "https" and (host(url) == site or host(url).endswith("." + site))


# --- polite downloads --------------------------------------------------------------------------------

_rules, _last = {}, {}


def _get(url):
    """Return (status, final address, headers, bytes)."""
    try:
        r = requests.get(url, headers=AGENT, timeout=20, stream=True)
        body = b""
        for part in r.iter_content(65536):
            body += part
            if len(body) > MAX_BYTES:
                raise Unreadable("page is too large")
        return r.status_code, r.url, r.headers, body
    except requests.RequestException as e:
        raise Unreadable(f"no connection ({type(e).__name__})") from None


def _parse_robots(text):
    """Return {agent: ([(allow, path)], delay)}."""
    groups, agents, open_group = {}, [], False
    for line in text.splitlines():
        name, _, value = line.split("#")[0].partition(":")
        name, value = name.strip().lower(), value.strip()
        if name == "user-agent":
            agents = agents + [value.lower()] if open_group else [value.lower()]
            open_group = True
            groups.setdefault(value.lower(), ([], [0]))
        elif name in ("allow", "disallow", "crawl-delay"):
            open_group = False
            for a in agents:
                if name != "crawl-delay":
                    if value:
                        groups[a][0].append((name == "allow", value))
                elif re.fullmatch(r"\d+(\.\d+)?", value):
                    groups[a][1][0] = float(value)
    return groups


def _allowed(rules, url):
    """The longest matching rule wins, and allow wins a tie (RFC 9309)."""
    p = _split(url)
    path = (p.path or "/") + ("?" + p.query if p.query else "")
    best = (0, True)
    for allow, pattern in rules:
        end = "$" if pattern.endswith("$") else ""
        regex = ".*".join(map(re.escape, pattern.removesuffix("$").split("*"))) + end
        if re.match(regex, path):
            best = max(best, (len(pattern), allow))
    return best[1]


def _fetch(url):
    """Download a page if robots.txt allows it, and pause between requests to the same site."""
    site = host(url)
    if site not in _rules:
        status, _, _, body = _get(f"https://{site}/robots.txt")
        if status in (401, 403, 429) or status >= 500:
            raise Unreadable(f"robots.txt is not available ({status})")
        _rules[site] = _parse_robots(body.decode("utf-8", "replace")) if status < 300 else {}
    groups = _rules[site]
    delay = 1
    for agent in ROBOTS:
        rules, wait = groups.get(agent) or groups.get("*") or ([], [0])
        if not _allowed(rules, url):
            raise Unreadable(f"robots.txt does not allow it ({agent})")
        if agent == NAME:
            delay = max(delay, wait[0])
    if delay > MAX_DELAY:
        raise Unreadable(f"robots.txt asks for {delay:.0f} seconds between pages")
    time.sleep(max(0, _last.get(site, 0) + delay - time.monotonic()))
    try:
        status, final, headers, body = _get(url)
    finally:
        _last[site] = time.monotonic()
    if status != 200:
        raise Unreadable(f"the site answered {status}")
    return final, headers, body


# --- feeds -------------------------------------------------------------------------------------------

def _plain(text):
    return " ".join(unescape(re.sub(r"<[^>]*>", " ", unescape(text or ""))).split())


def _date(text):
    for parse in (parsedate_to_datetime, datetime.fromisoformat):
        try:
            d = parse(text.strip())
            return (d if d.tzinfo else d.replace(tzinfo=timezone.utc)).astimezone(timezone.utc)
        except (ValueError, TypeError, AttributeError, OverflowError):
            pass


def parse_feed(feed, data):
    """Return the articles of an RSS or Atom feed. Entries without a title, date or own page are left out."""
    if b"<!ENTITY" in data:
        raise Unreadable("the feed defines its own entities")
    try:
        root = ET.fromstring(data)
    except (ET.ParseError, ValueError, LookupError) as e:
        raise Unreadable(f"not a valid feed ({type(e).__name__})") from None
    out = []
    for item in root.iter():
        if item.tag.split("}")[-1] not in ("item", "entry"):
            continue
        parts = {}
        for c in item:
            name = c.tag.split("}")[-1]
            text = "".join(c.itertext()).strip()
            if name == "link" and c.get("href") and c.get("rel", "alternate") == "alternate":
                text = c.get("href")
            if text:
                parts.setdefault(name, text)
        url = urljoin(feed["url"], parts.get("link", ""))
        when = next(filter(None, (_date(parts.get(n)) for n in ("pubDate", "published", "date", "updated"))), None)
        title = _plain(parts.get("title"))
        page = _split(url)
        if title and when and on_site(url, feed["site"]) and (page.path.strip("/") or page.query):     # no homepages
            summary = _plain(parts.get("description") or parts.get("summary") or parts.get("content"))
            out.append({"site": feed["site"], "publisher": feed["name"], "official": feed["type"] == "official",
                        "url": url, "date": when, "title": title, "summary": summary[:300], "body": feed.get("body")})
    return out


def read_feeds(cfg):
    """Return (all articles, {feed name: problem}). One broken feed never stops the others."""
    def one(feed):
        try:
            return feed["name"], parse_feed(feed, _fetch(feed["url"])[2]), None
        except Unreadable as e:
            return feed["name"], [], str(e)
    with ThreadPoolExecutor(8) as pool:
        results = list(pool.map(one, cfg["feeds"]))
    return [a for _, found, _ in results for a in found], {n: p or "no articles" for n, found, p in results if not found}


def recent(articles, days, used=(), now=None):
    """The articles of the last days, newest first, without duplicates and pages in used."""
    now = now or datetime.now(timezone.utc)
    out, seen = [], set(used)
    for a in sorted(articles, key=lambda a: a["date"], reverse=True):
        title = a["site"] + " " + re.sub(r"\W+", " ", a["title"].lower()).strip()
        if now - timedelta(days=days) <= a["date"] <= now + timedelta(hours=1) and not {key(a["url"]), title} & seen:
            seen |= {key(a["url"]), title}
            out.append(a)
    return out


# --- article text --------------------------------------------------------------------------------------

VOID = {"area", "base", "br", "col", "embed", "hr", "img", "input", "link", "meta", "source", "track", "wbr"}
SKIP = {"script", "style", "noscript", "template", "nav", "aside", "footer", "form", "button", "select", "svg",
        "figure", "figcaption", "iframe", "video", "audio", "header"}
TEXT = {"p", "li", "h2", "h3", "h4", "blockquote", "td"}
NOISE = re.compile(r"(^|[\s_-])(related|recirc\w*|comments?|disqus|newsletter|share|sharing|social|cookies?|"
                   r"promo|breadcrumbs?|tags|author-?bio|read-?more|popular|najcitanejsie|suvisiace)($|[\s_-])|(^|\s)(ads?|advert|advertisement)($|\s)", re.I)


class _Page(HTMLParser):
    """Collect the text blocks of a page, grouped by the area they are in."""

    def __init__(self, body_class):
        super().__init__(convert_charrefs=True)
        self.want, self.stack, self.areas, self.count = body_class, [], {}, 0

    def handle_starttag(self, tag, attrs):
        if tag == "br" and self.want:
            self._add("\n")
        if tag in VOID:
            return
        if tag in ("p", "li") and self.stack and self.stack[-1][0] == tag:      # closing tag left out
            self.stack.pop()
        self.count += 1
        attrs = dict(attrs)
        names = f"{attrs.get('class') or ''} {attrs.get('id') or ''}"
        skip = tag in SKIP or (tag not in ("html", "body", "main", "article") and bool(NOISE.search(names)))
        area = (self.want in (attrs.get("class") or "").split() if self.want
                else tag in ("body", "main", "article") or attrs.get("itemprop") == "articleBody")
        self.stack.append((tag, self.count, skip, area))

    def handle_endtag(self, tag):
        for i in range(len(self.stack) - 1, -1, -1):
            if self.stack[i][0] == tag:
                del self.stack[i:]
                return

    def _add(self, data):
        if any(s[2] for s in self.stack):
            return
        block = 0 if self.want else next((s[1] for s in reversed(self.stack) if s[0] in TEXT), None)
        if block is None:
            return
        linked = any(s[0] == "a" for s in self.stack)
        for tag, number, _, area in self.stack:
            if area:
                blocks = self.areas.setdefault((number, tag), {})
                blocks.setdefault(block, []).append((data, linked))

    handle_data = _add


def extract(page, body_class=None):
    """The article text of an HTML page, one paragraph per line, or an empty string."""
    p = _Page(body_class)
    p.feed(page)
    p.close()

    def text(blocks):
        kept = [b for b in blocks.values()
                if not any(linked for _, linked in b)                       # a block of nothing but links is a menu
                or re.search(r"\w", "".join(x for x, linked in b if not linked))]
        lines = [" ".join(x.split()) for b in kept for x in "".join(x for x, _ in b).split("\n")]
        return "\n".join(x for x in lines if x)

    areas = [(number, tag, text(blocks)) for (number, tag), blocks in p.areas.items()]
    if not areas:
        return ""
    everything = max(len(t) for _, _, t in areas)
    # The innermost area that still holds most of the text, so menus around the article are left out.
    good = [a for a in areas if a[1] != "body" and len(a[2]) >= everything * 0.5]
    return max(good)[2] if good else max(areas, key=lambda a: len(a[2]))[2]


def read_article(article):
    """Return the article's text, at most MAX_WORDS words. Raises Unreadable with the reason."""
    final, headers, body = _fetch(article["url"])
    if not on_site(final, article["site"]):
        raise Unreadable("the page moved to another site")
    if key(final) != key(article["url"]) and not _split(final).path.strip("/"):
        raise Unreadable("the page leads to the homepage")
    found = (re.search(r"charset=([\w-]+)", headers.get("content-type", ""), re.I)
             or re.search(r"<meta[^>]+charset=[\"']?([\w-]+)", body[:3000].decode("ascii", "ignore"), re.I))
    try:
        page = body.decode(found.group(1) if found else "utf-8", "replace")
    except LookupError:
        page = body.decode("utf-8", "replace")
    if re.search(r"isAccessibleForFree[\"']?\s*:\s*[\"']?false", page, re.I):
        raise Unreadable("the article is behind a paywall")
    text = extract(page, article.get("body"))
    words = 0
    lines = []
    for line in text.split("\n"):
        part = line.split()[:MAX_WORDS - words]
        words += len(part)
        lines.append(" ".join(part))
        if words >= MAX_WORDS:
            break
    if words < MIN_WORDS:
        raise Unreadable(f"only {words} words of text")
    return "\n".join(lines)
