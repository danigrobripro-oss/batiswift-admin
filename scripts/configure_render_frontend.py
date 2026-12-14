"""Injecte l'URL publique du BFF dans le frontend statique Render."""

from __future__ import annotations

import html
import ipaddress
import json
import os
import re
import sys
from pathlib import Path
from urllib.parse import urlsplit


def render_config(bff_url: str) -> str:
    value = bff_url.strip().rstrip("/")
    try:
        parsed = urlsplit(value)
        hostname = parsed.hostname
        _ = parsed.port
    except ValueError as exc:
        raise ValueError("BATISWIFT_BFF_URL doit être une URL HTTPS valide") from exc
    if (
        parsed.scheme != "https"
        or not hostname
        or parsed.path
        or parsed.query
        or parsed.fragment
        or parsed.username
        or parsed.password
    ):
        raise ValueError("BATISWIFT_BFF_URL doit être une origine HTTPS sans chemin")
    try:
        ipaddress.ip_address(hostname)
    except ValueError:
        labels = hostname.rstrip(".").split(".")
        if len(labels) < 2 or any(
            not re.fullmatch(r"[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?", label)
            for label in labels
        ):
            raise ValueError("BATISWIFT_BFF_URL contient un hôte invalide")
    return f"window.BATISWIFT_BFF_URL = {json.dumps(value)};\n"


def render_csp_meta(bff_url: str) -> str:
    value = bff_url.strip().rstrip("/")
    render_config(value)
    origin = html.escape(value, quote=True)
    return (
        '<meta data-render-csp="true" http-equiv="Content-Security-Policy" content="'
        "default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; "
        "img-src 'self' data:; font-src 'self'; "
        f"connect-src 'self' {origin}; base-uri 'self'; form-action 'self'"
        '">'
    )


def inject_csp(html: str, bff_url: str) -> str:
    meta = render_csp_meta(bff_url)
    marker = re.compile(r'<meta data-render-csp="true"[^>]*>', re.IGNORECASE)
    if marker.search(html):
        return marker.sub(meta, html, count=1)
    updated, count = re.subn(
        r"<head(?:\s[^>]*)?>",
        lambda match: f"{match.group(0)}\n  {meta}",
        html,
        count=1,
        flags=re.IGNORECASE,
    )
    if count != 1:
        raise ValueError("Impossible d'insérer la politique CSP dans le HTML frontend")
    return updated


def write_config(bff_url: str, destination: Path) -> None:
    destination.parent.mkdir(parents=True, exist_ok=True)
    destination.write_text(render_config(bff_url), encoding="utf-8")


def main() -> int:
    bff_url = os.environ.get("BATISWIFT_BFF_URL", "")
    if not bff_url:
        print("BATISWIFT_BFF_URL est requise pour le build frontend.", file=sys.stderr)
        return 2
    output = Path(__file__).resolve().parents[1] / "frontend/js/runtime-config.js"
    try:
        write_config(bff_url, output)
        for html_file in output.parents[1].glob("*.html"):
            html = html_file.read_text(encoding="utf-8")
            secured_html = inject_csp(html, bff_url)
            html_file.write_text(secured_html, encoding="utf-8")
    except ValueError as exc:
        print(str(exc), file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
