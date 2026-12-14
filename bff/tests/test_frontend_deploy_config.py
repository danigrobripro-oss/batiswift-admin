"""Contrats déploiement entre le frontend statique et le BFF."""

from __future__ import annotations

import importlib.util
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
SCRIPT_PATH = ROOT / "scripts/configure_render_frontend.py"
SPEC = importlib.util.spec_from_file_location("configure_render_frontend", SCRIPT_PATH)
assert SPEC is not None and SPEC.loader is not None
CONFIG_SCRIPT = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(CONFIG_SCRIPT)


def test_frontend_runtime_config_accepts_https_origin_and_encodes_it() -> None:
    assert CONFIG_SCRIPT.render_config('https://bff.example:8443/') == (
        'window.BATISWIFT_BFF_URL = "https://bff.example:8443";\n'
    )


@pytest.mark.parametrize(
    "value",
    [
        "",
        "http://bff.example",
        "https://bff.example/api",
        "https://user@bff.example",
        "https://bff.example:invalid",
    ],
)
def test_frontend_runtime_config_rejects_non_origin_urls(value: str) -> None:
    with pytest.raises(ValueError):
        CONFIG_SCRIPT.render_config(value)


def test_static_csp_is_narrowed_to_configured_bff_origin_and_rebuilt() -> None:
    source = "<html><head><title>Admin</title></head><body></body></html>"

    rendered = CONFIG_SCRIPT.inject_csp(source, "https://bff.example")
    updated = CONFIG_SCRIPT.inject_csp(rendered, "https://other-bff.example")

    assert "connect-src 'self' https://other-bff.example" in updated
    assert updated.count("data-render-csp") == 1
    assert "https://bff.example" not in updated


def test_static_html_loads_bff_config_before_each_application_script() -> None:
    frontend = ROOT / "frontend"
    for page in frontend.glob("*.html"):
        html = page.read_text(encoding="utf-8")
        if "/js/" not in html:
            continue
        app_scripts = [
            html.index(f'/js/{name}.js')
            for name in (
                "agent-ia",
                "cockpit",
                "finances",
                "prestataires",
                "securite",
                "stripeadmin",
            )
            if f'/js/{name}.js' in html
        ]
        if app_scripts:
            assert "/js/runtime-config.js" in html, page.name
            runtime_position = html.index('/js/runtime-config.js')
            assert all(runtime_position < position for position in app_scripts), page.name


def test_stripe_admin_frontend_no_longer_calls_agent_btp_directly() -> None:
    source = (ROOT / "frontend/js/stripeadmin.js").read_text(encoding="utf-8")
    assert "agent-btp.onrender.com" not in source
    assert "X-Admin-Secret" not in source
    assert "credentials: 'include'" in source


def test_admin_styles_use_only_fonts_allowed_by_the_csp() -> None:
    stylesheet = (ROOT / "frontend/css/admin.css").read_text(encoding="utf-8")
    policy = CONFIG_SCRIPT.render_csp_meta("https://bff.example")

    assert "googleapis.com" not in stylesheet
    assert "font-src 'self'" in policy
