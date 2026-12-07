# Security Policy

## Supported versions

The `main` branch is the supported release. Security fixes land there first.

## Reporting a vulnerability

Please **do not open a public issue** for a security problem.

Use [GitHub private vulnerability reporting](https://github.com/riefer02/advanced-notes/security/advisories/new)
or email **me@andrewriefenstahl.com**. Include the following.

- A description of the issue and its impact
- Steps to reproduce, or a proof of concept
- The affected endpoint, page, or commit if known

Use synthetic examples and redact user data, credentials, and database contents. I will acknowledge the report and coordinate a fix and disclosure timeline.

## Scope

In scope:

- Authentication and authorization bypasses
- Cross-user data access
- Injection, SSRF, and unsafe deserialization
- Leaks of secrets, tokens, or personal data
- Denial of service caused by an unbounded request or response

Out of scope:

- Findings that require a compromised device or browser extension
- Missing security headers without a demonstrated impact
- Automated scanner output without a reproducible issue

## Handling secrets

- Never commit `.env`, database dumps, or credentials.
- Store deployed service secrets in the deployment platform. Keep operator
  credentials and backup recovery keys in approved secret storage. Keep
  instance-specific runbooks and evidence in an ignored maintainer workspace.
- If a secret is exposed, rotate it first; deleting the file is not enough.

## Dependency changes

GitHub Actions runs Dependency Review on pull requests and blocks newly
introduced high and critical advisories reported in the dependency graph.
Workflow actions use full commit SHAs from their upstream repositories.
Dependabot proposes security updates and groups routine updates for review.

Check the locked production dependencies before deploying.

```bash
(cd backend && uv audit --locked --no-dev)
(cd frontend && pnpm audit --prod)
```

Review alerts for build and test dependencies as well. When a backend
dependency changes, commit the updated `uv.lock` and `requirements.txt`
together so Railway and local development use the same versions.
