# Environment Setup Guide

Complete guide for setting up environment variables and API credentials.

---

## Quick Start

1. **Create `.env` file** in `backend/` directory
2. **Add your OpenAI API key** (see below for instructions)
3. **Verify setup** by running the test script

## Required Environment Variables

Create a `.env` file in the `backend/` directory with the following variables:

```bash
# Flask Configuration
FLASK_ENV=development

# OpenAI API Configuration
# Get your key from: https://platform.openai.com/api-keys
OPENAI_API_KEY=sk-proj-your-actual-api-key-here
OPENAI_MODEL=gpt-6-luna
OPENAI_REASONING_EFFORT=none
TRANSCRIBE_MODEL=gpt-transcribe
OPENAI_EMBEDDING_MODEL=text-embedding-3-small

# Categorization Settings
# Confidence threshold for auto-categorization (0.0-1.0)
# Below this threshold, suggestions require manual confirmation
```


### Optional: account deletion and meal photos

Account deletion purges all app data even without Clerk credentials. To also delete the Clerk identity, set:

```bash
CLERK_SECRET_KEY=sk_test_...
```

Meal photo capture defaults to the same vision model as vinyl extraction. Override it without changing code:

```bash
MEAL_VISION_MODEL=gpt-4.1-mini
```

---

## Optional: Audio clips (S3 object storage)

Audio clips are **disabled by default**. If enabled, the backend stores original audio bytes in S3 (or an S3-compatible provider) and stores only metadata in the database.

### Enable the feature

Add to `backend/.env`:

```bash
AUDIO_CLIPS_ENABLED=true
```

### Required when enabled

```bash
S3_BUCKET=your-audio-bucket-name
```

### Common additional settings

```bash
AWS_REGION=us-east-1
AWS_ACCESS_KEY_ID=...
AWS_SECRET_ACCESS_KEY=...

# Optional for S3-compatible providers (R2/MinIO)
S3_ENDPOINT_URL=https://...

# Optional: isolate keys by environment within one bucket
APP_ENV=dev
# or: S3_KEY_PREFIX=dev

# Optional: bound direct-to-S3 uploads and account exports
MAX_PENDING_AUDIO_CLIPS=40
MAX_PENDING_AUDIO_BYTES=536870912   # 512 MB of unfinished uploads per user
MAX_EXPORT_AUDIO_BYTES=2147483648   # audio included in one export (2 GB)
MAX_CONCURRENT_AI_CALLS=2           # per-user in-flight AI requests (per worker)
SQLITE_SEMANTIC_SCAN_LIMIT=2000     # vectors scored per Ask on SQLite
```

See [`docs/audio-clips-s3.md`](./audio-clips-s3.md) for the upload/playback API flow and key prefix behavior.

### Example `.env` File

Copy this template to `backend/.env` and fill in your actual values:

```bash
FLASK_ENV=development
OPENAI_API_KEY=sk-proj-abc123...xyz789
OPENAI_MODEL=gpt-6-luna
OPENAI_REASONING_EFFORT=none
TRANSCRIBE_MODEL=gpt-transcribe
OPENAI_EMBEDDING_MODEL=text-embedding-3-small
```

---

## Getting an OpenAI API Key

### Step 1: Create an Account

1. Visit [https://platform.openai.com/signup](https://platform.openai.com/signup)
2. Sign up with email or continue with Google/Microsoft
3. Verify your email address

### Step 2: Generate API Key

1. Log in to [https://platform.openai.com/](https://platform.openai.com/)
2. Navigate to [API Keys](https://platform.openai.com/api-keys)
3. Click **"Create new secret key"**
4. Give it a name (e.g., "Chisos Dev")
5. **Copy the key immediately** - you won't be able to see it again!
6. Store it securely in your `backend/.env` file

### Step 3: Add Billing Credits

OpenAI requires a minimum balance to use the API:

1. Go to [Billing](https://platform.openai.com/account/billing)
2. Click **"Add payment method"**
3. Add a credit card
4. Add at least **$5** in credits
5. Set up usage limits (recommended: $10/month max)

### Step 4: Verify Setup

Test your API key works correctly:

```bash
cd backend
python -m app.services.test_categorizer
```

If successful, you'll see categorization results for test cases.

---

## API Costs & Usage

### GPT-6 Luna Pricing (2026)

| Metric | Cost |
|--------|------|
| Input tokens | $0.10 per 1M tokens |
| Output tokens | $0.50 per 1M tokens |
| Average per categorization | ~$0.0001 |
| 100 categorizations | ~$0.01 |
| 1,000 categorizations | ~$0.05 - $0.10 |

### Transcription Pricing

`gpt-transcribe` is **$0.0045 per audio minute** (~$0.27 per hour), billed by
audio duration. That is 50% more than the outgoing `gpt-4o-mini-transcribe`
($0.003/min).

### Typical Token Usage

- **Categorization prompt**: ~300 tokens
- **Structured output**: ~100 tokens
- **Total per request**: ~450-600 tokens
- **Transcription**: billed per audio minute, not tokens

**Example**: 
- 500 categorizations/month
- ~275,000 tokens/month
- **Cost: ~$0.05/month** with `OPENAI_REASONING_EFFORT=none`

### Cost Optimization Tips

1. **Keep `OPENAI_REASONING_EFFORT=none`** for short structured-output calls; reasoning tokens are billed as output
2. **Cache categorization results** - avoid re-analyzing identical text
3. **Set usage limits** - prevent unexpected charges
4. **Monitor usage** via OpenAI dashboard

---

## Model Configuration

### Available Models

| Model | Speed | Cost | Best For |
|-------|-------|------|----------|
| **gpt-6-luna** | ⚡ Fast | 💰 Cheap | Categorization (default) |
| gpt-6.1-terra | ⚡ Fast | 💰💰 Moderate | Higher-quality extraction |
| gpt-6.1-sol | 🐢 Slower | 💰💰💰 Higher | Complex reasoning |

`gpt-4o-mini` and the other GPT-4 series models shut down on 2027-01-14. The
`gpt-4o-*-transcribe` family shuts down on 2027-02-26.

### Changing Models

Edit `backend/.env`:

```bash
# Default (recommended)
OPENAI_MODEL=gpt-6-luna
OPENAI_REASONING_EFFORT=none

# Or use a more capable model. Terra also supports "none"; Astra and 6.1 Sol
# keep their default effort because they reject "none".
OPENAI_MODEL=gpt-6.1-terra
OPENAI_REASONING_EFFORT=none

# Transcription model
TRANSCRIBE_MODEL=gpt-transcribe
```

---

## Security Best Practices

### ✅ DO

- **Store keys in `.env` file** - never in code
- **Add `.env` to `.gitignore`** - already configured
- **Use separate keys** for dev/staging/production
- **Rotate keys periodically** (every 90 days)
- **Set usage limits** on OpenAI dashboard
- **Monitor API usage** regularly

### ❌ DON'T

- **Never commit `.env` file** to git
- **Never share API keys** publicly
- **Never embed keys** in frontend code
- **Never use production keys** in development
- **Never disable usage limits** without monitoring

### Key Rotation

If a key is compromised:

1. Go to [API Keys](https://platform.openai.com/api-keys)
2. Click **"Revoke"** on the compromised key
3. Generate a new key
4. Update `backend/.env` with new key
5. Restart backend server

---

## Troubleshooting

### Error: "OpenAI API key required"

**Cause:** `.env` file missing or `OPENAI_API_KEY` not set

**Solution:**
```bash
cd backend
echo "OPENAI_API_KEY=sk-proj-your-key-here" > .env
echo "OPENAI_MODEL=gpt-6-luna" >> .env
echo "OPENAI_REASONING_EFFORT=none" >> .env
echo "TRANSCRIBE_MODEL=gpt-transcribe" >> .env
```

### Error: "You exceeded your current quota"

**Cause:** No billing credits on OpenAI account

**Solution:**
1. Go to [Billing](https://platform.openai.com/account/billing)
2. Add payment method
3. Add at least $5 in credits

### Error: "Invalid API key"

**Cause:** API key is incorrect or revoked

**Solution:**
1. Verify key in `.env` matches OpenAI dashboard
2. Check for extra spaces or newlines
3. Generate a new key if needed

### Error: "Rate limit exceeded"

**Cause:** Too many requests in short time

**Solution:**
- Wait a few seconds and retry
- Reduce request frequency
- Upgrade to higher tier plan if needed

---

## Production Deployment

### Environment Variables in Production

Use your hosting platform's environment variable system:

**Heroku:**
```bash
heroku config:set OPENAI_API_KEY=sk-proj-...
heroku config:set OPENAI_MODEL=gpt-6-luna
heroku config:set OPENAI_REASONING_EFFORT=none
heroku config:set TRANSCRIBE_MODEL=gpt-transcribe
```

**AWS/Railway/Render:**
Use their environment variable UI to add:
- `OPENAI_API_KEY`
- `OPENAI_MODEL`
- `OPENAI_REASONING_EFFORT`
- `TRANSCRIBE_MODEL`

### Security Hardening

1. **Use secret management** (AWS Secrets Manager, Vault)
2. **Rotate keys** automatically
3. **Monitor usage** with alerts
4. **Set strict rate limits**
5. **Enable IP allowlisting** if supported

---

## Additional Resources

- [OpenAI API Documentation](https://developers.openai.com/api/docs)
- [OpenAI Pricing](https://developers.openai.com/api/docs/pricing)
- [OpenAI Best Practices](https://developers.openai.com/api/docs/guides/production-best-practices)
- [Rate Limits Guide](https://developers.openai.com/api/docs/guides/rate-limits)

