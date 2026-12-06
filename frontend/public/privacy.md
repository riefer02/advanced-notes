---
title: Chisos Privacy
description: What Chisos stores, where data goes, retention, and user controls.
url: https://chisos.xyz/privacy
updated: 2026-12-06
token_estimate: ~450
---

# Chisos Privacy

Last updated November 30, 2026. This page describes current behavior; it is not a legal contract.

## What Chisos stores

- Account identity from Clerk: name, email, username, and avatar if provided.
- What you capture: notes and transcripts, audio metadata (and audio when audio clips are enabled), meals, vinyl records and images, todos, folders, and tags.
- Product analytics: an event name, small properties such as IDs or counts, and a timestamp. No IP address, user agent, referrer, or free-text content.
- Usage counters used to enforce the free-tier limits.

## Where it goes

- **Clerk** handles sign-in and account identity.
- **OpenAI** processes transcription and AI analysis. Content submitted for those features is sent to OpenAI under its API terms.
- **AWS S3** stores audio and images when those features are enabled; **SES** sends admin notifications.
- **Railway** hosts the application and database.

## Retention

Analytics events are deleted after 365 days. Notes, meals, records, and audio stay until you delete them or delete your account. Account deletion removes your content, embeddings, shares, analytics, and queued notifications.

## Your controls

You can export your notes and data as JSON or Markdown from Settings, and you can delete your account from Settings. For anything else, contact me@andrewriefenstahl.com.

## Limits of this policy

Chisos is **not end-to-end encrypted**. Do not use it as a vault for secrets or regulated data. It is a personal project, not a commercial service contract.

## Canonical links

- Human-facing page: https://chisos.xyz/privacy
- Product overview: https://chisos.xyz/product.md
- Terms: https://chisos.xyz/terms.md
