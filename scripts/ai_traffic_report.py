#!/usr/bin/env python3
"""Summarize AI-agent traffic from Caddy JSON access logs.

AI coding agents compress a documentation visit into one or two HTTP requests
and usually send no referrer. That makes them invisible in client analytics but
visible in server logs. This script segments requests by known user-agent
fingerprints and AI-assistant referrers.

Usage:
    python3 scripts/ai_traffic_report.py /var/log/caddy/access.log
    cat access.log | python3 scripts/ai_traffic_report.py

The input is JSON Lines (Caddy's default `log { format json }`). Invalid lines
are skipped, so a partially written log does not break the report.
"""

from __future__ import annotations

import argparse
import json
import sys
from collections import Counter
from pathlib import Path
from typing import Iterable, TextIO

# Coding-agent fingerprints from the AEO research, plus named AI crawlers.
AGENT_PATTERNS = (
    "gptbot",
    "oai-searchbot",
    "chatgpt-user",
    "claudebot",
    "claude-user",
    "claude-searchbot",
    "anthropic-ai",
    "perplexitybot",
    "perplexity-user",
    "google-extended",
    "applebot-extended",
    "ccbot",
    "amazonbot",
    "meta-externalagent",
    "duckassistbot",
    "bytespider",
    "cohere-ai",
    "youbot",
    "axios/",
    "curl/",
    "got (sindresorhus/got)",
    "colly",
)
AI_REFERRERS = (
    "chatgpt.com",
    "chat.openai.com",
    "platform.openai.com",
    "claude.ai",
    "perplexity.ai",
    "labs.perplexity.ai",
    "gemini.google.com",
    "copilot.microsoft.com",
    "link.edgepilot.com",
)


def header_value(headers: dict, name: str) -> str:
    """Caddy stores headers as either strings or lists of strings."""
    for key, value in headers.items():
        if key.lower() != name.lower():
            continue
        if isinstance(value, list):
            return value[0] if value else ""
        return str(value or "")
    return ""


def classify(user_agent: str, referrer: str) -> tuple[str | None, str | None]:
    ua = user_agent.lower()
    for pattern in AGENT_PATTERNS:
        if pattern in ua:
            return pattern, None
    ref = referrer.lower()
    for domain in AI_REFERRERS:
        if domain in ref:
            return None, domain
    return None, None


def iter_events(stream: TextIO) -> Iterable[dict]:
    for line in stream:
        line = line.strip()
        if not line:
            continue
        try:
            event = json.loads(line)
        except json.JSONDecodeError:
            continue
        if isinstance(event, dict):
            yield event


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "logs",
        nargs="*",
        help="Caddy JSON log files. Omit to read stdin.",
    )
    args = parser.parse_args()

    total = 0
    ai_total = 0
    agent_signals: Counter[str] = Counter()
    referrer_signals: Counter[str] = Counter()
    paths: Counter[str] = Counter()
    statuses: Counter[int] = Counter()

    def consume(stream: TextIO) -> None:
        nonlocal total, ai_total
        for event in iter_events(stream):
            request = event.get("request")
            if not isinstance(request, dict):
                continue
            total += 1
            headers = request.get("headers") or {}
            if not isinstance(headers, dict):
                headers = {}
            ua = header_value(headers, "User-Agent")
            referrer = header_value(headers, "Referer")
            agent, ai_referrer = classify(ua, referrer)
            if not agent and not ai_referrer:
                continue

            ai_total += 1
            if agent:
                agent_signals[agent] += 1
            if ai_referrer:
                referrer_signals[ai_referrer] += 1
            uri = str(request.get("uri") or "/").split("?", 1)[0]
            paths[uri] += 1
            try:
                statuses[int(event.get("status", 0))] += 1
            except (TypeError, ValueError):
                pass

    if args.logs:
        for name in args.logs:
            path = Path(name)
            if not path.exists():
                print(f"skip: {name} does not exist", file=sys.stderr)
                continue
            with path.open(encoding="utf-8", errors="replace") as stream:
                consume(stream)
    else:
        consume(sys.stdin)

    share = (ai_total / total * 100) if total else 0.0
    print("AI traffic report")
    print(f"Requests:     {total:,}")
    print(f"AI requests:  {ai_total:,} ({share:.1f}%)")
    print()

    if agent_signals:
        print("By agent fingerprint:")
        for signal, count in agent_signals.most_common():
            print(f"  {signal:<28} {count:>8,}")
        print()

    if referrer_signals:
        print("By AI referrer:")
        for signal, count in referrer_signals.most_common():
            print(f"  {signal:<28} {count:>8,}")
        print()

    if paths:
        print("Top AI paths:")
        for path, count in paths.most_common(15):
            print(f"  {path:<40} {count:>8,}")
        print()

    if statuses:
        print("AI response statuses:")
        for status, count in sorted(statuses.items()):
            print(f"  {status:<28} {count:>8,}")

    if total == 0:
        print("No requests found. Pass a Caddy JSON log file or pipe logs on stdin.")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
