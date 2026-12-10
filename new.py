#!/usr/bin/env python3
"""
new.py: creates a content file with the right frontmatter already filled in.

    python new.py blog    "Abusing ADCS ESC1 in a lab"
    python new.py ctf     "Printer Spooler" --event "ExampleCTF 2026"
    python new.py machine "ExampleBox" --platform htb --os windows
    python new.py prolab  "Dante"
    python new.py cert    "CRTP"
    python new.py recent  "Placed 7th at ExampleCTF 2026"

Every type starts as draft: true, so a half-written file can never reach the
site by accident. Flip it to false when the post is ready AND allowed.
"""

from __future__ import annotations

import argparse
import datetime as dt
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
CONTENT = ROOT / "content"
TODAY = dt.date.today().isoformat()


def slugify(text: str) -> str:
    text = re.sub(r"[^\w\s-]", "", text.lower())
    return re.sub(r"[\s_]+", "-", text).strip("-")


BODY = """
## TL;DR

Two lines: the bug, and the trick that turned it into access.

## Recon

What you saw first, and what made you look twice.

```bash
# command only, with a one-line reason for running it
nmap -sC -sV -oA scans/initial 10.10.10.10
```

## The vulnerability

What it is and *why* it works under the hood. Mechanism, not just the name.

## Exploitation

Steps, payloads, output. Enough that a reader can reproduce it.

```powershell
# the actual abuse
Rubeus.exe kerberoast /outfile:hashes.txt
```

## Lessons and detection

How a defender would catch this: which event IDs, which log source, what the
telemetry looks like. This section is what separates a writeup from a dump.
"""


NOTE_BODY = """
## Theory

What this is, why it works under the hood, and where it fits in an attack
chain. Mechanism first, not just the name of the technique.

## Commands

Command only, one line of description each, grouped by tool. No explanation
clutter here: that is what Theory is for.

```bash
# enumerate SPNs on the domain
impacket-GetUserSPNs lab.local/user:pass -dc-ip 10.10.10.10
```
"""


def frontmatter(kind: str, title: str, args) -> str:
    base = [f'title: "{title}"']

    if kind == "blog":
        base += [f"date: {TODAY}", "tags: []", 'summary: ""']
    elif kind == "ctf":
        base += [
            "type: ctf",
            f'event: "{args.event or "CHANGE ME"}"',
            f'topic: {args.topic or "web"}',
            f"points: {args.points or 0}",
            f"event_end: {args.event_end or TODAY}   # nothing publishes before this date",
            f"date: {TODAY}",
            "tags: []",
            'summary: ""',
        ]
    elif kind == "machine":
        base += [
            "type: machine",
            f"platform: {args.platform or 'htb'}        # htb | thm | vulnhub | pg",
            f"os: {args.os or 'windows'}",
            f"difficulty: {args.difficulty or 'medium'}",
            "retired: CHANGE-ME        # YYYY-MM-DD. Build FAILS without a real date.",
            f"date: {TODAY}",
            "tags: []",
            'summary: ""',
        ]
    elif kind == "prolab":
        base += [
            "type: prolab",
            f"platform: {args.platform or 'htb'}",
            f"completed: {TODAY}",
            "machines: ",
            "walkthrough_allowed: false   # true ONLY if the platform allows solutions",
            "tags: []",
            'summary: ""',
        ]
    elif kind == "cert":
        base += [
            'issuer: ""',
            f"date: {TODAY}",
            "status: earned          # earned | in progress",
            "# order: 1               # uncomment to pin this card first on /certs/",
            'verify: ""              # Credly or issuer verification URL',
            'image: ""               # filename in static/assets/img/certs/',
            'image_alt: ""           # describe the badge for screen readers',
            "image_style: auto       # auto | badge | wide",
            "# NOTE: a cert file's body is never published. The card shows the",
            "# image, name, issuer, date and verify link only. Private notes",
            "# about the exam can safely live below the frontmatter.",
        ]
    elif kind == "recent":
        base += [f"date: {TODAY}"]
    elif kind == "note":
        base += [
            "order: 50               # lower numbers sort first on /notes/",
            'summary: ""             # one line, shown on the notes index',
            "tags: []",
        ]

    base.append("draft: true")
    return "---\n" + "\n".join(base) + "\n---\n"


def target_path(kind: str, title: str, args) -> Path:
    slug = slugify(title)
    if kind == "blog":
        return CONTENT / "blog" / f"{slug}.md"
    if kind == "ctf":
        if not args.event:
            sys.exit("ctf needs --event \"Event Name 2026\"")
        return CONTENT / "writeups" / "ctfs" / slugify(args.event) / f"{slug}.md"
    if kind == "machine":
        return CONTENT / "writeups" / "machines" / (args.platform or "htb") / f"{slug}.md"
    if kind == "prolab":
        return CONTENT / "writeups" / "prolabs" / f"{slug}.md"
    if kind == "cert":
        return CONTENT / "certs" / f"{slug}.md"
    if kind == "recent":
        return CONTENT / "recents" / f"{TODAY}-{slug}.md"
    if kind == "note":
        return CONTENT / "notes" / f"{slug}.md"
    sys.exit(f"unknown type: {kind}")


def main() -> int:
    p = argparse.ArgumentParser(description=__doc__,
                                formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("kind", choices=["blog", "ctf", "machine", "prolab", "cert",
                                    "recent", "note"])
    p.add_argument("title")
    p.add_argument("--event", help="CTF event name, e.g. \"ExampleCTF 2026\"")
    p.add_argument("--topic", help="CTF topic tag: web, pwn, crypto, ad, forensics, rev")
    p.add_argument("--points", type=int)
    p.add_argument("--event-end", dest="event_end", help="YYYY-MM-DD the event ends")
    p.add_argument("--platform", help="htb | thm | vulnhub | pg")
    p.add_argument("--os", help="windows | linux")
    p.add_argument("--difficulty", help="easy | medium | hard | insane")
    args = p.parse_args()

    path = target_path(args.kind, args.title, args)
    if path.exists():
        sys.exit(f"{path} already exists, not touching it")

    path.parent.mkdir(parents=True, exist_ok=True)
    if args.kind == "note":
        body = NOTE_BODY
    elif args.kind in {"blog", "ctf", "machine", "prolab"}:
        body = BODY
    else:
        body = "\n"
    path.write_text(frontmatter(args.kind, args.title, args) + body,
                    encoding="utf-8", newline="\n")

    print(f"created {path.relative_to(ROOT)}")
    print("  draft: true  <- flip to false when it is ready and allowed to publish")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
