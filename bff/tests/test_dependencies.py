"""Garde-fou dépendances de production du BFF.

Empêche qu'une dépendance utilisée par ``app/`` mais absente de
``requirements.txt`` (le fichier installé par Render) ne passe inaperçue :
le déploiement échoue alors au démarrage avec ModuleNotFoundError.
"""

from __future__ import annotations

import importlib
import re
from pathlib import Path

REQUIREMENTS = Path(__file__).resolve().parents[1] / "requirements.txt"
APP_PACKAGE = Path(__file__).resolve().parents[1] / "app"

STDLIB_AND_LOCAL = {
    "__future__", "abc", "argparse", "asyncio", "base64", "collections",
    "contextlib", "dataclasses", "datetime", "decimal", "enum", "functools",
    "hashlib", "hmac", "http", "io", "ipaddress", "itertools", "json",
    "logging", "math", "os", "pathlib", "re", "secrets", "string", "sys",
    "threading", "time", "types", "typing", "urllib", "uuid", "zlib",
    "app",
}

# Distribution -> module(s) importés, quand le nom diffère.
DISTRIBUTION_ALIASES = {
    "pydantic-settings": {"pydantic_settings"},
    "pyjwt": {"jwt"},
    "sqlalchemy[asyncio]": {"sqlalchemy"},
    "python-dotenv": {"dotenv"},
}


def _declared_distributions() -> set[str]:
    declared: set[str] = set()
    for line in REQUIREMENTS.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        name = re.split(r"[\s\[<>=!~;]", line, maxsplit=1)[0].strip().lower()
        if name:
            declared.add(name)
    return declared


def _imported_top_level_modules() -> set[str]:
    modules: set[str] = set()
    for path in APP_PACKAGE.rglob("*.py"):
        for line in path.read_text(encoding="utf-8", errors="replace").splitlines():
            match = re.match(r"^(?:import|from)\s+([a-zA-Z_][a-zA-Z0-9_]*)", line)
            if match:
                modules.add(match.group(1))
    return modules


def test_every_third_party_module_is_declared_in_requirements():
    declared = _declared_distributions()
    provided = set(DISTRIBUTION_ALIASES) | {
        module for modules in DISTRIBUTION_ALIASES.values() for module in modules
    }
    missing = sorted(
        module
        for module in _imported_top_level_modules() - STDLIB_AND_LOCAL - provided
        if module.lower() not in declared
    )
    assert not missing, (
        f"modules tiers importés mais absents de requirements.txt : {missing}"
    )


def test_httpx_is_declared():
    assert "httpx" in _declared_distributions(), (
        "httpx (utilisé par app.providers.*) doit être déclaré dans requirements.txt"
    )


def test_provider_modules_import_cleanly():
    for module in (
        "app.providers.commercial",
        "app.providers.agent_btp_ai",
        "app.providers.mistral",
        "app.providers.stripe",
        "app.providers.clevercloud",
        "app.providers.registry",
    ):
        importlib.import_module(module)
