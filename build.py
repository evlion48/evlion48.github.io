#!/usr/bin/env python3
# @build evlion48 portfolio
"""
build.py: turns content/*.md into a finished static site in docs/.

WHAT THIS IS
    A tiny static site generator. It reads Markdown files with YAML
    frontmatter, renders them into shared HTML templates, and writes plain
    static HTML into docs/. GitHub Pages serves docs/ directly.

WHAT THIS IS NOT
    It never talks to the network. It does not touch git. It does not deploy.
    Publishing is a separate, deliberate `git push`.

USAGE
    python build.py              # build into docs/
    python build.py --strict     # treat publishing warnings as errors

WHY A BUILD STEP AT ALL
    Without one, the nav, footer, meta tags and CSP would be copy-pasted into
    every page, and every new post would mean hand-editing index pages. Here
    the chrome lives in templates/base.html and all lists are generated from
    frontmatter, so adding a post is "write one Markdown file".
"""

from __future__ import annotations

import argparse
import datetime as dt
import html
import ipaddress
import re
import shutil
import sys
from dataclasses import dataclass, field
from email.utils import format_datetime
from pathlib import Path

import markdown
import yaml
from PIL import Image
from pygments.formatters import HtmlFormatter

ROOT = Path(__file__).resolve().parent
CONTENT = ROOT / "content"
TEMPLATES = ROOT / "templates"
STATIC = ROOT / "static"
OUT = ROOT / "docs"
# Marker proving docs/ is ours to overwrite. Protects against pointing the
# build at a folder that holds real files.
STAMP = ".build-stamp"

TODAY = dt.date.today()

MD_EXTENSIONS = [
    "extra",          # tables, fenced code, footnotes, attr_list, def_list
    "codehilite",     # Pygments highlighting at BUILD time, so zero client JS
    "sane_lists",
    "admonition",
    "toc",
]
MD_CONFIG = {
    "codehilite": {"css_class": "codehilite", "guess_lang": False},
    "toc": {"permalink": False},
}

# ----------------------------------------------------------------------------
# problem reporting
# ----------------------------------------------------------------------------

ERRORS: list[str] = []
WARNINGS: list[str] = []


def err(msg: str) -> None:
    ERRORS.append(msg)


def warn(msg: str) -> None:
    WARNINGS.append(msg)


# ----------------------------------------------------------------------------
# small helpers
# ----------------------------------------------------------------------------

def slugify(text: str) -> str:
    """Lowercase, hyphen-separated, URL-safe. URLs must never change later."""
    text = re.sub(r"[^\w\s-]", "", str(text).lower())
    return re.sub(r"[\s_]+", "-", text).strip("-")


def e(text) -> str:
    """HTML-escape anything heading into markup."""
    return html.escape(str(text), quote=True)


def read_template(name: str) -> str:
    return (TEMPLATES / name).read_text(encoding="utf-8")


def fill(template: str, ctx: dict) -> str:
    """Replace every {{key}} with ctx[key]. Missing keys become empty."""
    def sub(match: re.Match) -> str:
        return str(ctx.get(match.group(1), ""))
    return re.sub(r"\{\{([a-z_]+)\}\}", sub, template)


def split_frontmatter(raw: str, path: Path) -> tuple[dict, str]:
    """Split a '---' YAML header from the Markdown body."""
    if not raw.startswith("---"):
        err(f"{path}: missing YAML frontmatter (file must start with ---)")
        return {}, raw
    parts = raw.split("---", 2)
    if len(parts) < 3:
        err(f"{path}: frontmatter is not closed with a second ---")
        return {}, raw
    try:
        meta = yaml.safe_load(parts[1]) or {}
    except yaml.YAMLError as exc:
        err(f"{path}: broken YAML frontmatter: {exc}")
        return {}, parts[2]
    if not isinstance(meta, dict):
        err(f"{path}: frontmatter must be key: value pairs")
        return {}, parts[2]
    return meta, parts[2]


def render_markdown(body: str) -> str:
    md = markdown.Markdown(extensions=MD_EXTENSIONS, extension_configs=MD_CONFIG)
    return md.convert(body)


def as_date(value, path: Path, field_name: str):
    """Frontmatter dates arrive as date objects from YAML; be forgiving."""
    if value is None:
        return None
    if isinstance(value, dt.datetime):
        return value.date()
    if isinstance(value, dt.date):
        return value
    try:
        return dt.date.fromisoformat(str(value).strip())
    except ValueError:
        err(f"{path}: {field_name} '{value}' is not a YYYY-MM-DD date")
        return None


# ----------------------------------------------------------------------------
# leak scanner: advisory, never blocking
# ----------------------------------------------------------------------------

LEAK_PATTERNS = [
    ("NTLM hash pair", re.compile(r"\b[a-f0-9]{32}:[a-f0-9]{32}\b", re.I)),
    ("JWT", re.compile(r"\beyJ[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}")),
    ("AWS access key", re.compile(r"\bAKIA[0-9A-Z]{16}\b")),
    ("private key block", re.compile(r"-----BEGIN (?:[A-Z ]+ )?PRIVATE KEY-----")),
    ("Azure tenant-ish GUID in URL", re.compile(r"login\.microsoftonline\.com/[0-9a-f-]{36}", re.I)),
]
IPV4 = re.compile(r"\b(?:\d{1,3}\.){3}\d{1,3}\b")


def scan_for_leaks(text: str, path: Path) -> None:
    """
    Warns about things that must never reach a public page.

    Lab ranges (RFC1918, loopback, CGNAT, documentation ranges) are expected in
    writeups, so only routable public IPs are flagged. This is a seatbelt, not
    a substitute for the pre-publish checklist or gitleaks.
    """
    for label, pattern in LEAK_PATTERNS:
        if pattern.search(text):
            warn(f"{path}: possible {label} in content, check before pushing")

    for match in set(IPV4.findall(text)):
        try:
            addr = ipaddress.IPv4Address(match)
        except ValueError:
            continue
        if addr.is_private or addr.is_loopback or addr.is_link_local or addr.is_reserved:
            continue
        if addr in ipaddress.ip_network("100.64.0.0/10"):      # CGNAT
            continue
        if addr in ipaddress.ip_network("192.0.2.0/24"):       # TEST-NET-1
            continue
        warn(f"{path}: public IP address {match} in content, is that meant to be there?")


# ----------------------------------------------------------------------------
# content model
# ----------------------------------------------------------------------------

@dataclass
class Doc:
    """One piece of content, already rendered."""
    kind: str                     # blog | ctf | machine | prolab | cert | recent | page
    path: Path                    # source file
    meta: dict
    html: str
    url: str = ""
    slug: str = ""
    publishable: bool = True
    status: str = "published"     # published | embargoed | draft | blocked
    reason: str = ""

    @property
    def title(self) -> str:
        return str(self.meta.get("title", self.slug or self.path.stem))

    @property
    def date(self):
        return self.meta.get("_date")

    @property
    def tags(self) -> list[str]:
        raw = self.meta.get("tags") or []
        return [str(t) for t in raw] if isinstance(raw, list) else [str(raw)]

    @property
    def summary(self) -> str:
        return str(self.meta.get("summary", "") or "")


def load_docs(kind: str, pattern: str) -> list[Doc]:
    docs: list[Doc] = []
    base = CONTENT
    for path in sorted(base.glob(pattern)):
        if path.name.startswith("_"):
            continue
        raw = path.read_text(encoding="utf-8")
        meta, body = split_frontmatter(raw, path)
        if not meta:
            continue
        meta["_date"] = as_date(meta.get("date"), path, "date")
        doc = Doc(kind=kind, path=path, meta=meta, html="")
        doc.slug = slugify(meta.get("slug") or path.stem)
        scan_for_leaks(body, path)
        apply_gates(doc, body)
        doc.html = render_markdown(body)
        docs.append(doc)
    return docs


# Headings that give away a solution. Used only for Pro Labs, where HTB bans
# publishing solutions on all but a short list of Mini Pro Labs.
SOLUTION_HEADINGS = re.compile(
    r"^#{1,6}\s*(exploitation|attack path|privilege escalation|foothold|"
    r"initial access|getting (?:the )?flag|root flag|user flag|solution|"
    r"walkthrough|lateral movement)\b",
    re.I | re.M,
)


def apply_gates(doc: Doc, body: str) -> None:
    """
    Enforces the publishing rules in code instead of relying on memory.

    draft: true          -> never written to docs/
    CTF  before event_end-> skipped with a warning (normal, not an error)
    machine w/o retired  -> hard error, this one is genuinely dangerous
    prolab w/o permission-> hard error if the body contains solution headings
    """
    meta, path = doc.meta, doc.path

    if meta.get("draft") is True:
        doc.publishable, doc.status, doc.reason = False, "draft", "marked draft"
        return

    if doc.kind == "ctf":
        event_end = as_date(meta.get("event_end"), path, "event_end")
        if event_end is None:
            err(f"{path}: CTF writeup needs event_end (publish only after the event)")
            doc.publishable, doc.status = False, "blocked"
            return
        if event_end > TODAY:
            doc.publishable, doc.status = False, "embargoed"
            doc.reason = f"event ends {event_end}"
            warn(f"{path}: embargoed until {event_end}, not published this build")
            return

    if doc.kind == "machine":
        retired = as_date(meta.get("retired"), path, "retired")
        if retired is None:
            err(f"{path}: machine writeup needs a 'retired' date. Only retired "
                f"boxes may be published.")
            doc.publishable, doc.status = False, "blocked"
            return
        if retired > TODAY:
            doc.publishable, doc.status = False, "embargoed"
            doc.reason = f"retires {retired}"
            warn(f"{path}: box retires {retired}, not published this build")
            return

    if doc.kind == "prolab":
        allowed = bool(meta.get("walkthrough_allowed", False))
        if not allowed and SOLUTION_HEADINGS.search(body):
            err(f"{path}: walkthrough_allowed is false but the body has "
                f"solution-style headings. HTB bans Pro Lab solutions. Keep "
                f"this page to review, skills, prep advice and the certificate.")
            doc.publishable, doc.status = False, "blocked"
            return


# ----------------------------------------------------------------------------
# HTML fragments
# ----------------------------------------------------------------------------

IMG_SRC = re.compile(r'src="(/[^"]+)"')


def check_images(docs: list[Doc]) -> None:
    """
    Catches the two image mistakes that only show up AFTER you deploy.

    1. A referenced file that is not in static/. Locally you might still see
       it from a stale docs/ folder; on GitHub Pages it is a plain 404.

    2. Capital letters or spaces in filenames. Windows filesystems are
       case-INsensitive, so /assets/img/certs/CCNA.png and .../ccna.png are the
       same file on your laptop. GitHub Pages serves from Linux, which is
       case-SENSITIVE, so the wrong case is a hard 404 in production while
       working perfectly in local preview. This is the single most common way
       a Windows-built static site breaks on deploy.
    """
    for d in docs:
        for url in IMG_SRC.findall(d.html):
            target = STATIC / url.lstrip("/")
            if not target.exists():
                warn(f"{d.path}: image {url} is not in static/, it will 404 once deployed")

    img_root = STATIC / "assets" / "img"
    if img_root.exists():
        for path in img_root.rglob("*"):
            if path.is_dir() or path.name == ".gitkeep":
                continue
            if path.name != path.name.lower():
                warn(f"{path.relative_to(ROOT)}: filename has capital letters. "
                     f"Windows ignores case, GitHub Pages does not. Rename it lowercase.")
            if " " in path.name:
                warn(f"{path.relative_to(ROOT)}: filename contains spaces, which "
                     f"become %20 in URLs. Use hyphens.")


def nav_html(cfg: dict, current: str) -> str:
    out = []
    for item in cfg["nav"]:
        path, label = item["path"], item["label"]
        if path == "/":
            active = current == "/"
        else:
            active = current.startswith(path)
        attr = ' aria-current="page"' if active else ""
        out.append(f'      <a href="{e(path)}"{attr}>{e(label)}</a>')
    return "\n".join(out)


def badges_html(items, cls: str = "") -> str:
    if not items:
        return ""
    chips = "".join(
        f'<span class="badge {cls}">{e(t)}</span>' for t in items
    )
    return f'<span class="badges">{chips}</span>'


def section_head(title: str, note: str = "", more: tuple[str, str] | None = None) -> str:
    extra = ""
    if note:
        extra = f'<span class="dim mono" style="font-size:.8rem">{e(note)}</span>'
    if more:
        extra = f'<a class="more" href="{e(more[0])}">{e(more[1])} &rarr;</a>'
    return (
        f'<div class="section-head"><h2>{e(title)}</h2>{extra}</div>'
    )


def post_rows(docs: list[Doc], kind_badge: bool = True) -> str:
    rows = []
    for d in docs:
        date = d.date.isoformat() if d.date else ""
        badges = []
        if kind_badge:
            badges.append(d.kind)
        badges += d.tags[:2]
        rows.append(
            f'<li><a class="post-row" href="{e(d.url)}">'
            f'<time datetime="{e(date)}">{e(date)}</time>'
            f'<span class="t">{e(d.title)}</span>'
            f'{badges_html(badges)}</a></li>'
        )
    if not rows:
        return '<p class="dim mono">// nothing published here yet</p>'
    return f'<ul class="post-list">{"".join(rows)}</ul>'


def coming_soon(note: str = "") -> str:
    """
    Empty-state block for sections with nothing published yet.

    An empty page with no explanation reads as broken or abandoned. Saying
    "coming soon" and WHY it is empty (embargoes, retirement rules) turns the
    same emptiness into a deliberate choice, which is the impression you want
    on a page about publishing responsibly.
    """
    note_html = f'<p class="es-note dim">{e(note)}</p>' if note else ""
    return (
        '<div class="empty-state">'
        '<p class="es-title mono">coming soon'
        '<span class="cursor" aria-hidden="true"></span></p>'
        f'{note_html}</div>'
    )


def info_box(rows: list[tuple[str, str]]) -> str:
    """The metadata panel at the top of a writeup, styled as a terminal frame."""
    body = "".join(
        f'<div class="info-row"><span class="info-k">{e(k)}</span>'
        f'<span class="info-v">{v}</span></div>'
        for k, v in rows if v
    )
    return (
        '<div class="term-panel">'
        '<div class="term-chrome"><span class="dot"></span><span class="dot"></span>'
        '<span class="dot"></span><span class="title">info</span></div>'
        f'<div class="info-grid">{body}</div></div>'
    )


# ----------------------------------------------------------------------------
# page writer
# ----------------------------------------------------------------------------

class Site:
    def __init__(self, cfg: dict):
        self.cfg = cfg
        self.base = read_template("base.html")
        self.origin = f"https://{cfg['domain']}"
        self.pages: list[tuple[str, str]] = []   # (url, isoformat date) for sitemap

    def write(self, url: str, body: str, *, title: str, description: str = "",
              cwd: str = "~", cmd: str = "ls", head_extra: str = "",
              scripts: str = "", og_type: str = "website", og_title: str = "",
              lastmod: str = "", body_class: str = "") -> None:
        cfg = self.cfg
        ctx = {
            "title": e(title),
            "site_title": e(cfg["title"]),
            "description": e(description or cfg["description"]),
            "canonical": e(self.origin + url),
            "og_type": og_type,
            "og_title": e(og_title or title),
            "handle": e(cfg["handle"]),
            "cwd": e(cwd),
            "cmd": e(cmd),
            "nav": nav_html(cfg, url),
            "body": body,
            "year": TODAY.year,
            "head_extra": head_extra,
            "scripts": scripts,
            "body_class": body_class,
        }
        html_out = fill(self.base, ctx)

        target = OUT / (url.lstrip("/") or ".") / "index.html"
        if url == "/404":
            target = OUT / "404.html"
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(html_out, encoding="utf-8", newline="\n")
        if url != "/404":
            self.pages.append((url, lastmod or TODAY.isoformat()))



# ----------------------------------------------------------------------------
# page builders
# ----------------------------------------------------------------------------

def build_home(site: Site, cfg: dict, latest: list[Doc]) -> None:
    # Hero: the full text sits in data attributes with <noscript> fallbacks, so
    # a JS-off visitor still reads everything instantly.
    def prompt() -> str:
        return (f'<span class="prompt-user">{e(cfg["handle"])}@portfolio</span>'
                '<span class="prompt-sign">:</span>'
                '<span class="prompt-path">~</span>'
                '<span class="prompt-sign">$</span>')

    hero = f'''<section class="wrap hero">
  <div class="hero-term" data-typed-seq>
    <div>{prompt()} <span class="out" data-type-text="whoami"></span><noscript>whoami</noscript></div>
    <div class="out" data-type-text="{e(cfg["handle"])}" data-type-speed="55"></div>
    <noscript><div class="out">{e(cfg["handle"])}</div></noscript>
    <div>{prompt()} <span class="out" data-type-text="cat role.txt"></span><noscript>cat role.txt</noscript></div>
    <div class="out" data-type-text="{e(cfg["role"])}"></div>
    <noscript><div class="out">{e(cfg["role"])}</div></noscript>
    <div>{prompt()} <span class="cursor" data-type-cursor aria-hidden="true"></span></div>
  </div>

  <p class="lede">{e(cfg["lede"])}</p>

  <div class="hero-actions">
    <a class="btn btn-primary" href="/contact/">./contact</a>
    <a class="btn" href="/writeups/">cat writeups/</a>
    <a class="btn" href="/resume.pdf" download="{e(cfg.get("cv_filename", "resume.pdf"))}">$ wget resume.pdf</a>
  </div>
</section>'''

    cards = []
    for item in cfg["focus"]:
        cards.append(
            f'<div class="card"><h3><span class="accent">#</span> {e(item["title"])}</h3>'
            f'<p>{e(item["text"])}</p>'
            f'<div style="margin-top:.8rem">{badges_html(item.get("badges"), "badge-ad")}</div></div>'
        )
    focus = f'''<section class="wrap">
  {section_head("focus", more=("/about/", "./about --full"))}
  <div class="grid grid-2" style="margin-top:1.25rem">{"".join(cards)}</div>
</section>'''

    latest_html = f'''<section class="wrap">
  {section_head("latest", more=("/blog/", "ls -lt ~/blog"))}
  <div style="margin-top:.5rem">{post_rows(latest)}</div>
</section>'''

    site.write("/", hero + focus + latest_html,
               title=f'{cfg["title"]} | {cfg["role"].rstrip(".")}',
               description=cfg["description"], cmd="ls",
               scripts='<script type="module" src="/assets/js/typed.js"></script>')


def build_markdown_page(site: Site, doc: Doc, url: str, cwd: str, cmd: str,
                        extra_body: str = "") -> None:
    body = f'''<section class="wrap" style="padding-top:2.5rem">
  <h1>{e(doc.title)}</h1>
  <div class="prose">{doc.html}</div>
  {extra_body}
</section>'''
    site.write(url, body, title=f"{doc.title} | {site.cfg['title']}",
               description=doc.summary, cwd=cwd, cmd=cmd, og_type="profile")


def build_post(site: Site, doc: Doc, info: str = "") -> None:
    date = doc.date.isoformat() if doc.date else ""
    tags = badges_html(doc.tags)
    body = f'''<article class="wrap post" style="padding-top:2.5rem">
  <header class="post-col">
    <h1>{e(doc.title)}<span class="cursor" aria-hidden="true"></span></h1>
    <p class="meta dim" style="font-size:.85rem">
      <time datetime="{e(date)}">{e(date)}</time>{" &middot; " + tags if doc.tags else ""}
    </p>
  </header>
  {info}
  <div class="prose post-col">{doc.html}</div>
  <footer class="post-col post-foot">
    <a class="btn" href="{e(back_link(doc))}">cd ..</a>
  </footer>
</article>'''
    site.write(doc.url, body, title=f"{doc.title} | {site.cfg['title']}",
               description=doc.summary, cwd=cwd_for(doc), cmd=f"cat {doc.slug}.md",
               og_type="article",
               lastmod=date or TODAY.isoformat(),
               scripts='<script type="module" src="/assets/js/copy.js"></script>')


def cwd_for(doc: Doc) -> str:
    return {
        "blog": "~/blog",
        "ctf": "~/writeups/ctfs",
        "machine": "~/writeups/machines",
        "prolab": "~/writeups/prolabs",
        "recent": "~/recents",
    }.get(doc.kind, "~")


def back_link(doc: Doc) -> str:
    return {
        "blog": "/blog/",
        "ctf": "/writeups/ctfs/",
        "machine": "/writeups/machines/",
        "prolab": "/writeups/prolabs/",
        "recent": "/recents/",
    }.get(doc.kind, "/")


def build_blog(site: Site, posts: list[Doc]) -> None:
    body = f'''<section class="wrap" style="padding-top:2.5rem">
  <h1>blog</h1>
  <p class="lede">Research, tooling and technique deep dives. Long form, no filler.</p>
  <div style="margin-top:2rem">{post_rows(posts, kind_badge=False)}</div>
</section>'''
    site.write("/blog/", body, title=f"Blog | {site.cfg['title']}",
               description="Security research, tooling and technique deep dives by "
                           f"{site.cfg['handle']}.",
               cwd="~/blog", cmd="ls -lt")
    for post in posts:
        build_post(site, post)


def build_writeups_hub(site: Site, ctfs: list[Doc], machines: list[Doc],
                       prolabs: list[Doc]) -> None:
    def door(href: str, name: str, docs: list[Doc], blurb: str) -> str:
        if docs:
            label = f"{len(docs)} published"
            foot = (f'<p class="mono dim" style="font-size:.82rem;margin-top:.6rem">'
                    f'latest: {e(docs[0].title)}</p>')
        else:
            label = "coming soon"
            foot = ""
        return (
            f'<a class="card" href="{e(href)}">'
            f'<span class="tile-label">{label}</span>'
            f'<h3>{e(name)}</h3><p>{e(blurb)}</p>{foot}</a>'
        )

    body = f'''<section class="wrap" style="padding-top:2.5rem">
  <h1>writeups</h1>
  <p class="lede">Three doors. CTF challenges, individual boxes, and Pro Lab reviews.</p>
  <div class="grid grid-3" style="margin-top:2rem">
    {door("/writeups/ctfs/", "CTFs", ctfs, "Challenge solves grouped by event, published after the event ends.")}
    {door("/writeups/machines/", "Machines", machines, "Retired boxes from HTB, TryHackMe, VulnHub and Proving Grounds.")}
    {door("/writeups/prolabs/", "Pro Labs", prolabs, "Reviews, skills proved and prep advice. No solutions, platform rules come first.")}
  </div>
</section>'''
    site.write("/writeups/", body, title=f"Writeups | {site.cfg['title']}",
               description="CTF writeups, retired machine walkthroughs and Pro Lab "
                           "reviews.", cwd="~/writeups", cmd="ls")


def build_ctfs(site: Site, docs: list[Doc]) -> None:
    # Group by event, newest event first, because that is how people search.
    groups: dict[str, list[Doc]] = {}
    for d in docs:
        groups.setdefault(str(d.meta.get("event", "Uncategorised")), []).append(d)

    blocks = []
    for event, items in sorted(groups.items(),
                               key=lambda kv: max((i.date or dt.date.min) for i in kv[1]),
                               reverse=True):
        rows = []
        for d in items:
            points = d.meta.get("points")
            rows.append(
                f'<li><a class="post-row" href="{e(d.url)}">'
                f'<span class="t">{e(d.title)}</span>'
                f'{f"<span class=\'dim mono\' style=\'font-size:.82rem\'>{e(points)} pts</span>" if points else ""}'
                f'{badges_html(d.tags[:3])}</a></li>'
            )
        blocks.append(
            f'<div class="card" style="margin-bottom:1.25rem">'
            f'<h3 style="margin-top:0">{e(event)}</h3>'
            f'<ul class="post-list">{"".join(rows)}</ul></div>'
        )

    inner = "".join(blocks) or coming_soon()
    body = f'''<section class="wrap" style="padding-top:2.5rem">
  <h1>ctf writeups</h1>
  <p class="lede">Grouped by event. Nothing appears here before the event ends.</p>
  <div style="margin-top:2rem">{inner}</div>
</section>'''
    site.write("/writeups/ctfs/", body, title=f"CTF writeups | {site.cfg['title']}",
               description="CTF challenge writeups grouped by event.",
               cwd="~/writeups/ctfs", cmd="ls")

    for d in docs:
        rows = [
            ("event", e(d.meta.get("event", ""))),
            ("points", e(d.meta.get("points", ""))),
            ("solves", e(d.meta.get("solves", ""))),
            ("placing", e(d.meta.get("placing", ""))),
            ("topic", e(d.meta.get("topic", ""))),
            ("event ended", e(d.meta.get("event_end", ""))),
        ]
        build_post(site, d, info=info_box(rows))


def build_machines(site: Site, docs: list[Doc], platforms: dict) -> None:
    rows = []
    for d in docs:
        plat = platforms.get(str(d.meta.get("platform", "")), d.meta.get("platform", ""))
        rows.append(
            f'<tr><td><a href="{e(d.url)}">{e(d.title)}</a></td>'
            f'<td class="mono dim">{e(plat)}</td>'
            f'<td class="mono dim">{e(d.meta.get("os", ""))}</td>'
            f'<td class="mono dim">{e(d.meta.get("difficulty", ""))}</td>'
            f'<td class="mono dim">{e(d.meta.get("retired", ""))}</td></tr>'
        )
    table = (
        '<div class="table-wrap"><table><thead><tr>'
        '<th>box</th><th>platform</th><th>os</th><th>difficulty</th><th>retired</th>'
        f'</tr></thead><tbody>{"".join(rows)}</tbody></table></div>'
    ) if rows else coming_soon()

    body = f'''<section class="wrap" style="padding-top:2.5rem">
  <h1>machines</h1>
  <p class="lede">Retired boxes only. An active box never shows up here, the build refuses it.</p>
  <div style="margin-top:2rem">{table}</div>
</section>'''
    site.write("/writeups/machines/", body,
               title=f"Machine writeups | {site.cfg['title']}",
               description="Retired HTB, TryHackMe, VulnHub and Proving Grounds box "
                           "writeups.", cwd="~/writeups/machines", cmd="ls -l")

    for d in docs:
        plat = platforms.get(str(d.meta.get("platform", "")), d.meta.get("platform", ""))
        rows = [
            ("platform", e(plat)),
            ("os", e(d.meta.get("os", ""))),
            ("difficulty", e(d.meta.get("difficulty", ""))),
            ("retired", e(d.meta.get("retired", ""))),
            ("techniques", badges_html(d.tags)),
        ]
        build_post(site, d, info=info_box(rows))


def build_prolabs(site: Site, docs: list[Doc], platforms: dict) -> None:
    cards = []
    for d in docs:
        plat = platforms.get(str(d.meta.get("platform", "")), d.meta.get("platform", ""))
        cards.append(
            f'<a class="card" href="{e(d.url)}">'
            f'<span class="tile-label">{e(plat)}</span><h3>{e(d.title)}</h3>'
            f'<p>{e(d.summary)}</p></a>'
        )
    grid = (f'<div class="grid cert-grid" style="margin-top:2rem">{"".join(cards)}</div>'
            if cards else coming_soon())

    body = f'''<section class="wrap" style="padding-top:2.5rem">
  <h1>pro labs</h1>
  <p class="lede">
    Reviews, skills proved, certificates and prep advice. No attack paths and no
    flags: HTB bans publishing Pro Lab solutions, so this section respects that.
  </p>
  {grid}
</section>'''
    site.write("/writeups/prolabs/", body,
               title=f"Pro Lab reviews | {site.cfg['title']}",
               description="Pro Lab reviews, skills proved and prep advice.",
               cwd="~/writeups/prolabs", cmd="ls")

    for d in docs:
        plat = platforms.get(str(d.meta.get("platform", "")), d.meta.get("platform", ""))
        rows = [
            ("platform", e(plat)),
            ("completed", e(d.meta.get("completed", ""))),
            ("machines", e(d.meta.get("machines", ""))),
            ("skills", badges_html(d.tags)),
            ("solutions", "not published, platform rules"),
        ]
        build_post(site, d, info=info_box(rows))


def build_log(site: Site, published: list[Doc], embargoed: list[Doc]) -> None:
    """
    One table of everything published.

    Deliberate choice: embargoed entries are counted but NOT named. Naming an
    unreleased challenge tells the internet what you are working on mid-event.
    Engagement work never appears here in any form, by design.
    """
    rows = []
    for d in sorted(published, key=lambda x: x.date or dt.date.min, reverse=True):
        date = d.date.isoformat() if d.date else ""
        rows.append(
            f'<tr><td class="mono dim">{e(date)}</td>'
            f'<td class="mono">{e(d.kind)}</td>'
            f'<td><a href="{e(d.url)}">{e(d.title)}</a></td>'
            f'<td><span class="badge badge-ok">published</span></td></tr>'
        )
    table = (
        '<div class="table-wrap"><table><thead><tr>'
        '<th>date</th><th>type</th><th>name</th><th>status</th>'
        f'</tr></thead><tbody>{"".join(rows)}</tbody></table></div>'
    ) if rows else coming_soon()

    pending = ""
    if embargoed:
        pending = (
            f'<p class="dim mono" style="margin-top:1.5rem;font-size:.85rem">'
            f'// {len(embargoed)} writeup(s) finished and waiting on an embargo '
            f'(event end or box retirement). Names stay hidden until then.</p>'
        )

    body = f'''<section class="wrap" style="padding-top:2.5rem">
  <h1>writeup log</h1>
  <p class="lede">Everything published, newest first.</p>
  <div style="margin-top:2rem">{table}</div>
  {pending}
</section>'''
    site.write("/writeups/log/", body, title=f"Writeup log | {site.cfg['title']}",
               description="Every published writeup, newest first.",
               cwd="~/writeups/log", cmd="cat log")


def content_image(filename, subdir: str, alt: str, path: Path,
                  style: str = "auto") -> str:
    """
    Renders an <img> for a file in static/assets/img/<subdir>/.

    Reads real pixel dimensions with Pillow and writes them into width/height
    attributes, so the browser reserves the right box before the file arrives
    and nothing jumps around as the page loads (Cumulative Layout Shift).

    The caller decides the frame. This only produces the image itself.
    """
    if not filename:
        return ""

    name = str(filename).strip()
    if name.startswith("/"):
        url = name
        src = STATIC / name.lstrip("/")
    else:
        url = f"/assets/img/{subdir}/{name}"
        src = STATIC / "assets" / "img" / subdir / name

    if not src.exists():
        warn(f"{path}: image '{name}' not found at "
             f"static/assets/img/{subdir}/{name}, card will render without it")
        return ""

    size_kb = src.stat().st_size / 1024
    if size_kb > 400:
        warn(f"{path}: image '{name}' is {size_kb:.0f} KB. Run "
             f"'python addimg.py' on it to strip metadata and shrink it.")

    dims = ""
    try:
        with Image.open(src) as img:
            dims = f' width="{img.width}" height="{img.height}"'
    except Exception as exc:          # a corrupt file must not kill the build
        warn(f"{path}: could not read dimensions of '{name}': {exc}")

    return (f'<img class="cert-img" src="{e(url)}" alt="{e(alt)}"{dims} '
            f'loading="lazy" decoding="async">')


def build_certs(site: Site, docs: list[Doc]) -> None:
    """
    Compact cert tiles.

    Every card has the same shape: a fixed-height image box on top, then
    status, title, issuer and a verify link. Uniform footprint means a square
    Credly badge and an A4 landscape scan sit side by side without the grid
    looking like a ransom note.

    The markdown body of a cert file is deliberately NOT rendered. A cert card
    is a proof tile, not an article: badge, name, issuer, date, verify link.
    Anything you write in the body is ignored, so notes you want to keep for
    yourself can live there safely.
    """
    cards = []
    for d in docs:
        verify = d.meta.get("verify")
        status = str(d.meta.get("status", "earned"))
        badge_cls = "badge-ok" if status == "earned" else "badge-warn"
        issuer = d.meta.get("issuer", "")
        when = d.meta.get("date", "")

        img = content_image(
            d.meta.get("image"), "certs",
            str(d.meta.get("image_alt") or f"{d.title} certificate"),
            d.path,
        )
        # The image box is a link so the full-size original is one click away.
        thumb = (f'<a class="cert-thumb" href="{e("/assets/img/certs/" + str(d.meta.get("image")))}" '
                 f'aria-label="Open full size certificate">{img}</a>') if img else ""

        meta_line = (f'<p class="cert-meta mono dim">{e(issuer)}'
                     f'{" &middot; " + e(when) if when else ""}</p>')
        verify_btn = (f'<a class="btn btn-sm" href="{e(verify)}" '
                      f'rel="noopener noreferrer nofollow">verify &rarr;</a>'
                      if verify else "")

        cards.append(
            f'<div class="card cert-card">'
            f'{thumb}'
            f'<div class="badges" style="margin-bottom:.4rem">'
            f'<span class="badge {badge_cls}">{e(status)}</span></div>'
            f'<h3>{e(d.title)}</h3>'
            f'{meta_line}'
            f'{verify_btn}'
            f'</div>'
        )

    grid = (f'<div class="grid cert-grid" style="margin-top:2rem">{"".join(cards)}</div>'
            if cards else '<p class="dim mono">// nothing here yet</p>')
    body = f'''<section class="wrap" style="padding-top:2.5rem">
  <h1>certifications</h1>
  {grid}
</section>'''
    site.write("/certs/", body, title=f"Certifications | {site.cfg['title']}",
               description="Certifications, issuers and verification links.",
               cwd="~/certs", cmd="ls")


def first_paragraph(html_text: str) -> str:
    """
    Pulls the opening paragraph out of rendered markdown, to use as a teaser.

    Used when a recents entry has no explicit `summary:`. Falling back to the
    first paragraph means an entry written without frontmatter extras still
    gets a sensible preview instead of an empty card.
    """
    match = re.search(r"<p>.*?</p>", html_text, re.S)
    return match.group(0) if match else ""


def build_recents(site: Site, docs: list[Doc]) -> None:
    """
    Timeline of achievements, each one linking to its own page.

    The timeline shows date, title and a teaser. The full write-up lives at
    /recents/<slug>/ so an entry can grow into a real story (what happened,
    what it took, what you learned) without bloating the timeline.
    """
    ordered = sorted(docs, key=lambda x: x.date or dt.date.min, reverse=True)

    items = []
    for d in ordered:
        date = d.date.isoformat() if d.date else ""
        teaser = f"<p>{e(d.summary)}</p>" if d.summary else first_paragraph(d.html)
        # `link:` in frontmatter points the entry somewhere else (a blog post,
        # a cert page, an external writeup) instead of generating a page that
        # would only repeat what already exists.
        target = str(d.meta.get("link") or d.url)
        label = str(d.meta.get("link_label") or "read more")
        items.append(
            f'<li class="tl-item">'
            f'<time datetime="{e(date)}" class="tl-date">{e(date)}</time>'
            f'<div class="tl-body">'
            f'<h3><a href="{e(target)}">{e(d.title)}</a></h3>'
            f'<div class="prose tl-teaser">{teaser}</div>'
            f'<a class="btn btn-sm" href="{e(target)}">{e(label)} &rarr;</a>'
            f'</div></li>'
        )

    timeline = (f'<ul class="timeline">{"".join(items)}</ul>' if items
                else '<p class="dim mono">// nothing here yet</p>')
    body = f'''<section class="wrap" style="padding-top:2.5rem">
  <h1>recents</h1>
  <div style="margin-top:2rem">{timeline}</div>
</section>'''
    site.write("/recents/", body, title=f"Recents | {site.cfg['title']}",
               description="Timeline of CTF placings, certifications and milestones.",
               cwd="~/recents", cmd="ls -lt")

    # One page per entry, except entries that point somewhere else.
    for d in ordered:
        if not d.meta.get("link"):
            build_post(site, d)


def note_sorted(docs: list[Doc]) -> list[Doc]:
    """Notes are a curriculum, not a feed: explicit order first, then title."""
    def key(d: Doc):
        try:
            pos = int(d.meta.get("order"))
        except (TypeError, ValueError):
            pos = 10_000
        return (pos, d.title.lower())
    return sorted(docs, key=key)


# Rendered markdown gets an id on every heading (the toc extension), so the
# jump bar can link straight to the two halves of a note.
HAS_THEORY = re.compile(r'<h2[^>]*id="theory"', re.I)
HAS_COMMANDS = re.compile(r'<h2[^>]*id="commands"', re.I)


def build_notes(site: Site, docs: list[Doc]) -> None:
    """
    Study notes, one page per topic, each split into Theory and Commands.

    The split is the whole point: Theory explains why a technique works, and
    Commands is a clean, clutter-free list you can copy from mid-engagement.
    Mixing the two makes both worse, which is why they get separate halves and
    a jump bar rather than being interleaved.
    """
    ordered = note_sorted(docs)

    cards = []
    for d in ordered:
        halves = []
        if HAS_THEORY.search(d.html):
            halves.append('<span class="badge badge-ad">theory</span>')
        if HAS_COMMANDS.search(d.html):
            halves.append('<span class="badge badge-ok">commands</span>')
        cards.append(
            f'<a class="card note-card" href="{e(d.url)}">'
            f'<h3>{e(d.title)}</h3>'
            f'<p>{e(d.summary)}</p>'
            f'<div class="badges note-halves">{"".join(halves)}</div>'
            f'</a>'
        )

    grid = (f'<div class="grid grid-3" style="margin-top:2rem">{"".join(cards)}</div>'
            if cards else coming_soon())

    body = f'''<section class="wrap" style="padding-top:2.5rem">
  <h1>notes</h1>
  {grid}
</section>'''
    site.write("/notes/", body, title=f"Notes | {site.cfg['title']}",
               description="Study notes by topic: theory on why each technique "
                           "works, plus a clean command reference.",
               cwd="~/notes")

    for d in ordered:
        build_note_page(site, d)


def build_note_page(site: Site, doc: Doc) -> None:
    jumps = []
    if HAS_THEORY.search(doc.html):
        jumps.append('<a class="btn btn-sm" href="#theory">theory</a>')
    if HAS_COMMANDS.search(doc.html):
        jumps.append('<a class="btn btn-sm" href="#commands">commands</a>')
    jump_bar = (f'<div class="note-jump post-col">{"".join(jumps)}</div>'
                if jumps else "")

    tags = badges_html(doc.tags)
    body = f'''<article class="wrap post" style="padding-top:2.5rem">
  <header class="post-col">
    <h1>{e(doc.title)}<span class="cursor" aria-hidden="true"></span></h1>
    {f'<p class="meta dim" style="font-size:.85rem">{tags}</p>' if doc.tags else ""}
  </header>
  {jump_bar}
  <div class="prose post-col notes-body">{doc.html}</div>
  <footer class="post-col post-foot">
    <a class="btn" href="/notes/">cd ..</a>
  </footer>
</article>'''
    site.write(doc.url, body, title=f"{doc.title} | Notes | {site.cfg['title']}",
               description=doc.summary, cwd="~/notes", og_type="article",
               scripts='<script type="module" src="/assets/js/copy.js"></script>')


def build_contact(site: Site, doc: Doc | None) -> None:
    cfg = site.cfg
    # The address is assembled by JS from two data attributes, so the plain
    # string never sits in the HTML for a scraper to grep.
    mail = (f'<span class="mono" data-email-user="{e(cfg["email_user"])}" '
            f'data-email-domain="{e(cfg["email_domain"])}">'
            f'<noscript>{e(cfg["email_user"])} [at] {e(cfg["email_domain"])}</noscript>'
            f'</span>')
    links = "".join(
        f'<li><a class="post-row" href="{e(s["url"])}" rel="me noopener">'
        f'<span class="t">{e(s["label"])}</span>'
        f'<span class="dim mono" style="font-size:.8rem">{e(s["url"])}</span></a></li>'
        for s in cfg["socials"]
    )
    intro = doc.html if doc else f"<p>{e(cfg['open_to'])}</p>"
    body = f'''<section class="wrap contact-page">
  <h1>contact</h1>
  <div class="prose">{intro}</div>
  <div class="card contact-card">
    <span class="tile-label">email</span>
    <p class="tile-value">{mail}</p>
  </div>
  <div class="contact-links">
    <ul class="post-list">{links}</ul>
  </div>
</section>'''
    site.write("/contact/", body, title=f"Contact | {site.cfg['title']}",
               description=f"Get in touch with {cfg['handle']}.",
               cwd="~/contact", cmd="./contact", body_class="page-contact",
               scripts='<script type="module" src="/assets/js/mail.js"></script>')


def build_404(site: Site) -> None:
    body = '''<section class="wrap" style="padding-top:4rem">
  <div class="hero-term" style="max-width:52ch">
    <div><span class="prompt-sign">$</span> <span class="out">cd</span> <span class="k">$REQUESTED_PAGE</span></div>
    <div class="out" style="color:var(--alert)">bash: page: command not found</div>
    <div><span class="prompt-sign">$</span> <span class="cursor" aria-hidden="true"></span></div>
  </div>
  <h1>404</h1>
  <p class="lede">That path does not exist. Nothing personal.</p>
  <div class="hero-actions">
    <a class="btn btn-primary" href="/">cd ~</a>
    <a class="btn" href="/writeups/">cat writeups/</a>
  </div>
</section>'''
    site.write("/404", body, title=f"404 | {site.cfg['title']}",
               description="Page not found.", cmd="cd")


# ----------------------------------------------------------------------------
# feeds, robots, and the files GitHub Pages needs
# ----------------------------------------------------------------------------

def write_file(rel: str, text: str) -> None:
    target = OUT / rel
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(text, encoding="utf-8", newline="\n")


def build_feeds(site: Site, posts: list[Doc]) -> None:
    cfg, origin = site.cfg, site.origin

    items = []
    for d in posts[:30]:
        when = dt.datetime.combine(d.date or TODAY, dt.time(12, 0),
                                   tzinfo=dt.timezone.utc)
        items.append(f"""    <item>
      <title>{e(d.title)}</title>
      <link>{origin}{d.url}</link>
      <guid isPermaLink="true">{origin}{d.url}</guid>
      <pubDate>{format_datetime(when)}</pubDate>
      <description>{e(d.summary or d.title)}</description>
    </item>""")

    write_file("rss.xml", f"""<?xml version="1.0" encoding="UTF-8"?>
<rss version="2.0" xmlns:atom="http://www.w3.org/2005/Atom">
  <channel>
    <title>{e(cfg["title"])}</title>
    <link>{origin}/</link>
    <description>{e(cfg["description"])}</description>
    <language>en</language>
    <atom:link href="{origin}/rss.xml" rel="self" type="application/rss+xml"/>
{chr(10).join(items)}
  </channel>
</rss>
""")

    urls = "".join(
        f"  <url><loc>{origin}{url}</loc><lastmod>{lastmod}</lastmod></url>\n"
        for url, lastmod in sorted(set(site.pages))
    )
    write_file("sitemap.xml",
               '<?xml version="1.0" encoding="UTF-8"?>\n'
               '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">\n'
               f"{urls}</urlset>\n")

    write_file("robots.txt",
               f"User-agent: *\nAllow: /\n\nSitemap: {origin}/sitemap.xml\n")

    # RFC 9116 requires Expires. An expired security.txt is worse than none,
    # so it is regenerated one year out on every build.
    expires = dt.datetime.combine(TODAY.replace(year=TODAY.year + 1), dt.time(0, 0),
                                  tzinfo=dt.timezone.utc)
    write_file(".well-known/security.txt",
               f"Contact: mailto:{cfg['email_user']}@{cfg['email_domain']}\n"
               f"Expires: {expires.strftime('%Y-%m-%dT%H:%M:%SZ')}\n"
               f"Preferred-Languages: en\n"
               f"Canonical: {origin}/.well-known/security.txt\n")

    # CNAME must exist in the published folder on EVERY build. If it is missing,
    # GitHub Pages silently forgets the custom domain and falls back to
    # <user>.github.io. .nojekyll stops Pages running Jekyll over our output.
    write_file("CNAME", f"{cfg['domain']}\n")
    write_file(".nojekyll", "")


def build_code_css() -> None:
    """Pygments stylesheet, generated at build time so code needs no client JS."""
    css = HtmlFormatter(style="monokai", cssclass="codehilite").get_style_defs(".codehilite")
    write_file("assets/css/code.css",
               "/* generated by build.py: do not edit, edit the Pygments style instead */\n"
               ".codehilite{background:var(--bg-soft)!important;border:1px solid var(--border);"
               "border-radius:var(--radius);padding:0;overflow:hidden;margin:0 0 1.25rem}\n"
               ".codehilite pre{background:transparent;border:0;border-radius:0;margin:0;"
               "padding:1rem}\n"
               f"{css}\n")


def copy_static() -> None:
    """Everything in static/ lands at the site root, keeping its structure."""
    if not STATIC.exists():
        return
    for src in STATIC.rglob("*"):
        if src.is_dir():
            continue
        dest = OUT / src.relative_to(STATIC)
        dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(src, dest)


def clean_output() -> None:
    """
    Wipe docs/ before a build, but refuse to delete a folder we did not make.
    The stamp file is the proof of ownership.
    """
    if OUT.exists():
        has_files = any(OUT.iterdir())
        if has_files and not (OUT / STAMP).exists():
            sys.exit(f"refusing to wipe {OUT}: no {STAMP} marker found. "
                     f"If this folder really is generated output, create the "
                     f"marker file and run again.")
        shutil.rmtree(OUT)
    OUT.mkdir(parents=True)
    (OUT / STAMP).write_text(f"generated by build.py on {TODAY.isoformat()}\n",
                             encoding="utf-8")


# ----------------------------------------------------------------------------
# main
# ----------------------------------------------------------------------------

def assign_urls(docs: list[Doc]) -> None:
    """URL layout mirrors the content tree. Never change a published URL."""
    for d in docs:
        rel = d.path.relative_to(CONTENT)
        if d.kind == "blog":
            d.url = f"/blog/{d.slug}/"
        elif d.kind == "ctf":
            event_dir = slugify(rel.parent.name)
            d.url = f"/writeups/ctfs/{event_dir}/{d.slug}/"
        elif d.kind == "machine":
            platform_dir = slugify(rel.parent.name)
            d.url = f"/writeups/machines/{platform_dir}/{d.slug}/"
        elif d.kind == "prolab":
            d.url = f"/writeups/prolabs/{d.slug}/"
        elif d.kind == "note":
            d.url = f"/notes/{d.slug}/"
        elif d.kind == "recent":
            # Strip the leading YYYY-MM-DD- from the filename so the URL reads
            # /recents/crte-passed/ instead of /recents/2026-11-27-crte-passed/.
            d.url = f"/recents/{re.sub(r'^\d{4}-\d{2}-\d{2}-', '', d.slug)}/"


def cert_sorted(docs: list[Doc]) -> list[Doc]:
    """
    Orders cert cards.

    An optional `order:` number in frontmatter pins a cert to a position
    (lower comes first). Anything without one falls in behind, newest first.
    That way the cert you most want a recruiter to see stays top-left even
    when you earn something newer later.
    """
    def key(d: Doc):
        try:
            pin = int(d.meta.get("order"))
        except (TypeError, ValueError):
            pin = 10_000                      # unpinned certs go after pinned ones
        when = d.date or dt.date.min
        return (pin, -when.toordinal())

    return sorted(docs, key=key)


def newest_first(docs: list[Doc]) -> list[Doc]:
    return sorted(docs, key=lambda d: d.date or dt.date.min, reverse=True)


def main() -> int:
    parser = argparse.ArgumentParser(description="Build the evlion48 portfolio.")
    parser.add_argument("--strict", action="store_true",
                        help="treat publishing warnings as errors")
    args = parser.parse_args()

    cfg = yaml.safe_load((ROOT / "site.yaml").read_text(encoding="utf-8"))

    # ---- load every collection -------------------------------------------
    blog = load_docs("blog", "blog/*.md")
    ctfs = load_docs("ctf", "writeups/ctfs/*/*.md")
    machines = load_docs("machine", "writeups/machines/*/*.md")
    prolabs = load_docs("prolab", "writeups/prolabs/*.md")
    certs = load_docs("cert", "certs/*.md")
    recents = load_docs("recent", "recents/*.md")
    notes = load_docs("note", "notes/*.md")
    pages = {d.path.stem: d for d in load_docs("page", "pages/*.md")}

    all_docs = blog + ctfs + machines + prolabs + certs + recents + notes
    assign_urls(all_docs)
    check_images(all_docs)

    # ---- stop here if anything is a hard publishing error -----------------
    if ERRORS or (args.strict and WARNINGS):
        report()
        print("\nBUILD FAILED. Nothing was written.", file=sys.stderr)
        return 1

    def live(docs: list[Doc]) -> list[Doc]:
        return newest_first([d for d in docs if d.publishable])

    blog_live, ctf_live = live(blog), live(ctfs)
    machine_live, prolab_live = live(machines), live(prolabs)
    recents_live = live(recents)
    notes_live = [d for d in notes if d.publishable]
    writeups_live = newest_first(ctf_live + machine_live + prolab_live)
    embargoed = [d for d in all_docs if d.status == "embargoed"]

    # ---- write the site ---------------------------------------------------
    # The hero and the About page both link to /resume.pdf. If the file is
    # not there, those buttons 404 silently, which is worse than having no
    # button at all when a recruiter is the one clicking it.
    if not (STATIC / "resume.pdf").exists():
        warn("static/resume.pdf is missing, so the 'wget resume.pdf' buttons "
             "will 404. Drop your CV there and rebuild.")

    clean_output()
    copy_static()
    build_code_css()

    site = Site(cfg)
    # Anything can be kept off the landing page with `home: false` in its
    # frontmatter. It stays published and listed on its own section page,
    # it just does not appear in the "latest" list.
    latest_pool = [d for d in blog_live + writeups_live + recents_live
                   if d.meta.get("home") is not False]
    latest_mixed = newest_first(latest_pool)[:3]
    build_home(site, cfg, latest_mixed)
    build_blog(site, blog_live)
    build_writeups_hub(site, ctf_live, machine_live, prolab_live)
    build_ctfs(site, ctf_live)
    build_machines(site, machine_live, cfg["platforms"])
    build_prolabs(site, prolab_live, cfg["platforms"])
    build_log(site, writeups_live, embargoed)
    build_certs(site, cert_sorted([d for d in certs if d.publishable]))
    build_recents(site, recents_live)
    build_notes(site, notes_live)
    build_contact(site, pages.get("contact"))
    if "about" in pages:
        build_markdown_page(site, pages["about"], "/about/", "~/about", "cat about.md",
                            extra_body='<p style="margin-top:2rem">'
                                       '<a class="btn btn-primary" href="/resume.pdf" '
                                       f'download="{cfg.get("cv_filename", "resume.pdf")}">'
                                       '$ wget resume.pdf</a></p>')
    build_404(site)
    build_feeds(site, newest_first(blog_live + writeups_live))

    report()
    print(f"\nBuilt {len(site.pages)} pages into {OUT}")
    print(f"  blog {len(blog_live)} | ctf {len(ctf_live)} | machines {len(machine_live)}"
          f" | prolabs {len(prolab_live)} | certs {len(certs)} | recents {len(recents)}"
          f" | notes {len(notes_live)}")
    if embargoed:
        print(f"  {len(embargoed)} embargoed and withheld")
    return 0


def report() -> None:
    for w in WARNINGS:
        print(f"WARN  {w}")
    for x in ERRORS:
        print(f"ERROR {x}", file=sys.stderr)


if __name__ == "__main__":
    raise SystemExit(main())
