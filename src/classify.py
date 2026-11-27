"""URL-Normalisierung, Hashing und Quellenerkennung fuer den Rezeptimport.

Eine Rezept-URL kommt oft in mehreren gleichwertigen Schreibweisen herein -
mit Tracking-Parametern vom Teilen-Menü, als `youtu.be`-Kurzlink, als
`/shorts/`-Pfad oder ueber `m.youtube.com`. normalize_url() bringt sie auf
eine kanonische Form, damit store.find() per Hash echte Duplikate erkennt
statt eine zweite Kopie desselben Rezepts anzulegen (Ablauf-Schritt 2 in
DESIGN.md Abschnitt 5).
"""
from __future__ import annotations

import hashlib
import re
from typing import Literal
from urllib.parse import parse_qsl, urlencode, urlparse, urlunparse

SourceKind = Literal["site", "youtube", "claude", "unsupported"]

_YOUTUBE_HOSTS = {"www.youtube.com", "youtube.com", "m.youtube.com", "youtu.be"}

# Claude-Links (Artefakte, geteilte Chats) liefern nur eine Anwendungshuelle; der Inhalt
# kommt aus einer API hinter einer Cloudflare-Pruefung, gemessen am 2026-11-27: curl und
# ein Chrome ohne Fenster bekommen 403 (add-jsonld-recipe-import, proposal.md). Deshalb
# eine eigene Art, die app.py ohne jeden Abruf beantwortet.
_CLAUDE_DOMAINS = ("claude.ai", "claude.site")


def _is_claude_host(host: str) -> bool:
    host = host.split(":")[0]
    return any(host == d or host.endswith("." + d) for d in _CLAUDE_DOMAINS)

# utm_* ist ein Praefix (utm_source, utm_medium, ...), die uebrigen sind
# einzelne bekannte Tracking-Parameter, siehe DESIGN.md Abschnitt 6.
_TRACKING_PREFIXES = ("utm_",)
_TRACKING_PARAMS = {"fbclid", "gclid", "si"}

_SHORTS_PATH_RE = re.compile(r"^/shorts/([^/?#]+)")


def _extract_youtube_id(parsed) -> str | None:
    host = parsed.netloc.lower()

    if host == "youtu.be":
        video_id = parsed.path.lstrip("/").split("/")[0]
        return video_id or None

    shorts_match = _SHORTS_PATH_RE.match(parsed.path)
    if shorts_match:
        return shorts_match.group(1)

    if parsed.path == "/watch":
        params = dict(parse_qsl(parsed.query))
        return params.get("v")

    return None


def youtube_video_id(url: str) -> str | None:
    """Die Video-ID einer YouTube-Adresse, oder None, wenn keine darin steckt (etwa bei
    einem Kanal- oder Playlist-Link). `sources/youtube.py` braucht sie fuer den
    Transkript-Endpunkt und liest sie hier statt mit einem zweiten Parser."""
    return _extract_youtube_id(urlparse(url.strip()))


def normalize_url(url: str) -> str:
    parsed = urlparse(url.strip())
    host = parsed.netloc.lower()

    if host in _YOUTUBE_HOSTS:
        video_id = _extract_youtube_id(parsed)
        if video_id:
            return f"https://www.youtube.com/watch?v={video_id}"
        # Unbekanntes YouTube-URL-Muster (z.B. ein Kanal- oder Playlist-Link):
        # normal weiterverarbeiten statt eine Video-ID zu erfinden. classify()
        # erkennt die Domain trotzdem als "youtube".

    pairs = parse_qsl(parsed.query, keep_blank_values=True)
    kept = sorted(
        (k, v) for k, v in pairs
        if k not in _TRACKING_PARAMS and not k.startswith(_TRACKING_PREFIXES)
    )
    query = urlencode(kept)

    path = parsed.path
    if len(path) > 1 and path.endswith("/"):
        path = path.rstrip("/")

    return urlunparse((parsed.scheme, host, path, parsed.params, query, ""))


def url_hash(url: str) -> str:
    normalized = normalize_url(url)
    return hashlib.sha256(normalized.encode("utf-8")).hexdigest()[:16]


def classify(url: str) -> SourceKind:
    parsed = urlparse(url.strip())
    if parsed.scheme not in ("http", "https"):
        return "unsupported"
    host = parsed.netloc.lower()
    if host in _YOUTUBE_HOSTS:
        return "youtube"
    if _is_claude_host(host):
        return "claude"
    return "site"
