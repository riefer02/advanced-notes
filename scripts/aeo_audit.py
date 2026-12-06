#!/usr/bin/env python3
"""Audit the public Agentic Engine Optimization (AEO) surface.

Checks the files agents actually fetch from https://chisos.xyz:

- required public files exist and are non-empty
- agent-permissions.json is valid and has the required shape
- Markdown links to local agent files resolve
- token estimates stay inside the AEO budgets
- frontmatter token estimates are close to the computed value
- index.html advertises the Markdown and permissions files
- Caddy serves explicit content types and token-count headers

Usage:
    python3 scripts/aeo_audit.py

Exits non-zero on errors. Warnings are reported but do not fail the run.
"""

from __future__ import annotations

import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PUBLIC = ROOT / "frontend" / "public"
INDEX = ROOT / "frontend" / "index.html"
CADDY = ROOT / "frontend" / "Caddyfile"
VITE_CONFIG = ROOT / "frontend" / "vite.config.ts"

REQUIRED_FILES = {
    "llms.txt": 5_000,
    "llms-full.txt": 10_000,
    "product.md": 25_000,
    "skill.md": 3_000,
    "privacy.md": 1_000,
    "terms.md": 1_000,
}

# Public non-file routes that are legitimate link targets in the Markdown docs.
PUBLIC_ROUTES = {
    "/",
    "/privacy",
    "/terms",
    "/robots.txt",
    "/sitemap.xml",
    "/sign-up",
    "/sign-in",
}

LOCAL_LINK = re.compile(r"\]\((/[^)\s#]*)\)")
TOKEN_FRONTMATTER = re.compile(r"^token_estimate:\s*~?([0-9][0-9,]*)\s*$", re.MULTILINE)

errors: list[str] = []
warnings: list[str] = []


def error(message: str) -> None:
    errors.append(message)


def warn(message: str) -> None:
    warnings.append(message)


def estimate_tokens(text: str) -> int:
    """Cheap, predictable token estimate (~4 characters per token)."""
    return max(1, (len(text) + 3) // 4)


def read(path: Path) -> str:
    try:
        return path.read_text(encoding="utf-8")
    except FileNotFoundError:
        error(f"missing required file: {path.relative_to(ROOT)}")
        return ""


def check_required_files() -> dict[str, str]:
    contents: dict[str, str] = {}
    for name, budget in REQUIRED_FILES.items():
        path = PUBLIC / name
        text = read(path)
        if not text:
            continue
        contents[name] = text
        tokens = estimate_tokens(text)
        level = "error" if tokens > budget else "ok"
        print(f"  {name:<16} {tokens:>7,} tokens  {len(text):>8,} chars  [{level}]")
        if tokens > budget:
            error(f"{name} is {tokens:,} tokens, over the {budget:,} token budget")
    return contents


def check_agent_permissions() -> None:
    path = PUBLIC / ".well-known" / "agent-permissions.json"
    text = read(path)
    if not text:
        return
    try:
        data = json.loads(text)
    except json.JSONDecodeError as exc:
        error(f"agent-permissions.json is not valid JSON: {exc}")
        return

    metadata = data.get("metadata")
    if not isinstance(metadata, dict):
        error("agent-permissions.json: metadata must be an object")
    else:
        for key in ("schema_version", "last_updated"):
            if not metadata.get(key):
                error(f"agent-permissions.json: metadata.{key} is required")
    if not isinstance(data.get("strict"), bool):
        error("agent-permissions.json: strict must be a boolean")
    if not isinstance(data.get("resource_rules"), list):
        error("agent-permissions.json: resource_rules must be an array")
    if not isinstance(data.get("action_guidelines"), list):
        error("agent-permissions.json: action_guidelines must be an array")
    print(f"  agent-permissions.json  {len(text):,} chars  [ok]")


def check_links(contents: dict[str, str]) -> None:
    for name, text in contents.items():
        for link in sorted(set(LOCAL_LINK.findall(text))):
            if link in PUBLIC_ROUTES:
                continue
            target = PUBLIC / link.lstrip("/")
            if not target.exists():
                error(f"{name}: local link {link} does not resolve in frontend/public/")


def check_token_frontmatter(contents: dict[str, str]) -> None:
    for name, text in contents.items():
        if not name.endswith(".md"):
            continue
        match = TOKEN_FRONTMATTER.search(text)
        if not match:
            warn(f"{name}: no token_estimate in frontmatter")
            continue
        declared = int(match.group(1).replace(",", ""))
        actual = estimate_tokens(text)
        drift = abs(declared - actual) / actual
        if drift > 0.3:
            warn(f"{name}: token_estimate ~{declared} drifts {drift:.0%} from computed {actual}")


def check_index() -> None:
    text = read(INDEX)
    if not text:
        return
    needles = {
        'type="text/markdown"': "Markdown alternate link",
        'href="/product.md"': "product.md alternate target",
        'href="/llms.txt"': "llms.txt alternate link",
        'rel="agent-permissions"': "agent-permissions link",
        'application/ld+json': "JSON-LD structured data",
        '"@type": "SoftwareApplication"': "SoftwareApplication schema",
    }
    missing = 0
    for needle, label in needles.items():
        if needle not in text:
            error(f"index.html: missing {label}")
            missing += 1
    print(f"  index.html  agent links + JSON-LD  [{'ok' if not missing else 'see errors'}]")


def check_serving() -> None:
    caddy = read(CADDY)
    if caddy:
        for name in (
            "llms.txt",
            "product.md",
            "skill.md",
            "llms-full.txt",
            "privacy.md",
            "terms.md",
        ):
            if f"/{name}" not in caddy:
                error(f"Caddyfile: no AEO header or type rule for /{name}")
            match = re.search(rf'header /{re.escape(name)} X-Token-Count "~?([0-9,]+)"', caddy)
            if not match:
                warn(f"Caddyfile: no X-Token-Count header for /{name}")
                continue
            declared = int(match.group(1).replace(",", ""))
            path = PUBLIC / name
            if not path.exists():
                continue
            actual = estimate_tokens(path.read_text(encoding="utf-8"))
            drift = abs(declared - actual) / actual
            if drift > 0.3:
                warn(
                    f"Caddyfile: X-Token-Count for /{name} is ~{declared}, "
                    f"{drift:.0%} from computed {actual}"
                )
        if "text/markdown" not in caddy:
            error("Caddyfile: Markdown files are not served as text/markdown")
        if "handle @agentfiles" not in caddy:
            error("Caddyfile: AEO files can fall through to the SPA shell instead of 404")
        print("  Caddyfile  content types, token headers, 404 guard  [ok]")

    vite = read(VITE_CONFIG)
    if vite:
        for crawler in ("GPTBot", "ClaudeBot", "PerplexityBot", "Google-Extended"):
            if crawler not in vite:
                error(f"vite.config.ts: {crawler} is not explicitly allowed in robots.txt")
        if "disallow: PRIVATE_PATHS" not in vite:
            error("vite.config.ts: robots rules do not disallow authenticated routes")
        if "'/library'" not in vite:
            error("vite.config.ts: /library is missing from PRIVATE_PATHS")
        print("  vite.config.ts  crawler allowlist + private route blocks  [ok]")


def main() -> int:
    print("AEO audit\n")
    print("Public agent files:")
    contents = check_required_files()

    print("\nAgent permissions:")
    check_agent_permissions()

    print("\nCross-checks:")
    check_links(contents)
    check_token_frontmatter(contents)
    check_index()
    check_serving()

    print()
    if warnings:
        print(f"{len(warnings)} warning(s):")
        for message in warnings:
            print(f"  - {message}")
        print()
    if errors:
        print(f"{len(errors)} error(s):")
        for message in errors:
            print(f"  - {message}")
        return 1

    print("AEO surface is consistent.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
