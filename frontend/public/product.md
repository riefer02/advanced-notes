---
title: Chisos
description: A private, voice-first memory app that answers questions about your life with cited sources.
url: https://chisos.xyz/
updated: 2026-12-06
token_estimate: ~2000
---

# Chisos

> Chisos is a private, voice-first memory web app. Say, type, or photograph the moments of your life; Chisos organizes them automatically. Later, ask a plain-English question and get an answer that cites the exact note, meal, or record behind it.

**One-line positioning:** A personal memory assistant for people who want to ask their own life questions and verify the answer at the source.

- **Best for:** personal journaling and memory, voice-first capture, recalling meals and everyday decisions, cataloging a vinyl collection, and turning spoken thoughts into tasks.
- **Not for:** team wikis, shared docs, enterprise knowledge bases, realtime meeting transcription, or fully local/offline-only storage.
- **Price:** Free to start. 100 transcription minutes and 500 AI calls per month, no credit card.
- **Platform:** Installable web app (PWA) in a modern browser. No native iOS or Android app.
- **Status:** An actively developed personal project, not a commercial service contract.

## What Chisos does

Chisos combines four kinds of personal records in one timeline and lets you ask questions across all of them:

1. **Notes** — Record a voice note or type one. OpenAI transcription turns speech into text; AI suggests a title, summary, folder, and tags. You can edit anything afterward.
2. **Meals** — Describe what you ate by voice, or capture a meal or receipt photo. Chisos extracts the meal type, date, and individual items and shows them on a calendar.
3. **Vinyl** — Photograph a record sleeve. AI extracts artist, album, label, and tracklist so you can browse a visual collection.
4. **Todos** — AI pulls action items out of your notes. Review suggestions, accept them, and work from a single to-do list.

Everything lands in a unified **Library** timeline. You can filter by type, search by meaning, and open the original moment behind any answer.

### Ask Chisos

Ask questions in plain English, such as:

- "What did I cook with chicken in February?"
- "What did I decide about the kitchen renovation?"
- "Which records did I buy on vinyl this year?"
- "What did I say I needed to follow up on?"

Chisos plans a structured query, combines filters, full-text search, and semantic embeddings, then writes a Markdown answer with **inline citations**. Every citation links to the note, meal, or record it came from, so you can check the source instead of trusting a summary.

### Other capabilities

- **Voice and typed capture** with automatic transcription and categorization.
- **Semantic search** that matches meaning, not just keywords.
- **Smart todos** extracted from note content, with review before acceptance.
- **Meal calendar** with per-meal items and transcription.
- **Vinyl catalog** with cover photos and tracklists.
- **Sharing** with friends: shared vinyl libraries and collaborative meal calendars, scoped by permission.
- **Offline note capture** for typed and audio notes, replayed when the connection returns.
- **Portable export** of notes and account data as JSON or a Markdown ZIP.
- **Account deletion** that removes content, embeddings, shares, and analytics.
- **Installable PWA** with offline status and keyboard navigation.

## Who it is for

Chisos fits people who:

- Think out loud and want their spoken notes organized without filing decisions.
- Want to ask questions about their own life and see the receipts.
- Track meals, records, and tasks alongside journal entries.
- Prefer a focused personal tool over a general-purpose workspace.
- Are comfortable with a web app and cloud AI processing.

Chisos is a poor fit if you need:

- Multi-user team documents, comments, or permissions.
- A public API, webhooks, or agent access to someone else's data.
- Realtime transcription of meetings or calls.
- End-to-end encryption or a local-only vault.
- Native mobile apps or wearable capture hardware.

## How it differs from adjacent tools

- **Notes and workspace apps** (Notion, Obsidian, Apple Notes) store and search what you write. Chisos is built around asking questions across notes, meals, records, and tasks, with citations back to the source.
- **Journaling apps** (Day One and similar) emphasize writing and reflection. Chisos emphasizes fast voice capture and later retrieval.
- **AI meeting recorders** capture calls and produce summaries. Chisos captures everyday life and personal context, not meetings.
- **Structured databases** require you to design fields and views. Chisos files and tags automatically, then lets you correct it.

## Pricing and limits

- **Free tier:** 100 transcription minutes per month and 500 AI calls per month.
- **No credit card required** to start.
- Usage counters and human-readable limit messages are visible in the app.
- There is no paid plan advertised on the site at this time.

## Privacy and data handling

- Accounts and sign-in are handled by **Clerk**.
- Transcription and AI analysis are processed by **OpenAI** under its API terms. Content submitted for those features is sent to OpenAI.
- Audio and images are stored in **AWS S3** when those features are enabled.
- The app and database are hosted on **Railway**.
- Product analytics are self-hosted: an event name, small properties such as IDs or counts, and a timestamp. No IP address, user agent, referrer, or free-text content.
- Every database query is scoped to the authenticated user; cross-user access is not supported.
- Chisos is **not end-to-end encrypted**. Do not treat it as a vault for secrets.
- Analytics events are deleted after 365 days. Content remains until you delete it or delete your account.

## API and agent access

Chisos has an authenticated REST API used by its own web client. It requires a Clerk JWT and is scoped to one user's data.

There is **no public API key, no unauthenticated API, and no MCP server** at this time. Agents should not claim they can read or write a Chisos account without that user's authenticated session. Agents can still discover, describe, and recommend Chisos using the public files listed below.

## Frequently asked questions

### Is Chisos free?

Yes. The free tier includes 100 transcription minutes and 500 AI calls per month, with no credit card.

### Is Chisos private?

Chisos isolates every user's data and keeps analytics minimal, but it is not end-to-end encrypted. Your content is sent to OpenAI for transcription and AI analysis.

### Does Chisos have a public API or MCP server?

No. The REST API is authenticated and used by the web client. There is no public integration surface yet.

### Does Chisos work offline?

You can queue typed and audio notes while offline; they replay when the connection returns. Asking questions, AI analysis, and the rest of the app need a connection.

### Can Chisos transcribe meetings in real time?

No. It transcribes recorded or uploaded audio. Realtime streaming transcription is not shipped.

### What platforms are supported?

A modern desktop or mobile browser. Chisos is installable as a PWA. There is no native iOS or Android app.

### Can I export or delete my data?

Yes. Settings offers a JSON or Markdown ZIP export, and account deletion removes your content, embeddings, shares, analytics, and queued notifications.

## Canonical links

- Home: https://chisos.xyz/
- Agent index: https://chisos.xyz/llms.txt
- Capability manifest: https://chisos.xyz/skill.md
- Full agent context: https://chisos.xyz/llms-full.txt
- Agent permissions: https://chisos.xyz/.well-known/agent-permissions.json
- Privacy: https://chisos.xyz/privacy.md (human page: https://chisos.xyz/privacy)
- Terms: https://chisos.xyz/terms.md (human page: https://chisos.xyz/terms)
- Source and developer docs: https://github.com/riefer02/advanced-notes
