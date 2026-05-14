# MeetMind — Platform Access Requirements

> **Purpose:** Everything needed to unblock real Google Meet and Zoom integration.
> Each section covers: what we need, why, who must act, cost, and exact steps.

---

## Executive Summary

MeetMind needs real-time audio access to live meetings to transcribe, analyze, and respond.
Three platforms must be unlocked:

| Platform | API | Status | Blocker | Cost | Who Acts |
|---|---|---|---|---|---|
| **Recall.ai** | Bot API | GA | Need API key (business email signup) | Paid — usage-based | Engineering |
| **Google Meet** | Media API | Developer Preview | Need Workspace account + GCP project enrolled | Free (during preview) | Workspace Admin + Engineering |
| **Zoom** | RTMS | GA | Must contact Zoom sales to enable | Likely requires Business/Enterprise plan | Account Owner + Engineering |

---

## 1. Recall.ai — Meeting Bot API

### What It Is
Third-party service that sends a **bot participant** into Google Meet, Zoom, or Teams meetings.
The bot records audio, sends real-time transcripts via webhooks, and can speak back into the meeting (Output Media API).

### Why We Need It
- **Fastest path** to a working integration across all three platforms
- Single API covers Google Meet + Zoom + Microsoft Teams
- Already GA, production-grade, used by hundreds of companies
- We already built `RecallConnector` and `RecallTTSChannel` — code is ready, just needs an API key

### What We Need
1. **API key** from Recall.ai
2. **A business email address** (they don't accept @gmail.com signups)

### Signup Steps
1. Go to: **https://us-west-2.recall.ai/auth/signup**
2. Register with a **business/company email** (e.g., name@yourcompany.com)
3. Choose region: `us-west-2` (default) or `eu-west-1`
4. Receive API token after account verification
5. Add token to `.env`: `RECALL_API_KEY=your_token_here`

### Pricing
- Usage-based (per bot-minute)
- Free trial credits may be available — check with their sales
- Pricing page: https://www.recall.ai/pricing

### What's Already Built (Code Ready)
- [meetmind/audio/recall_connector.py](meetmind/audio/recall_connector.py) — sends bot, receives webhooks, processes transcripts
- [meetmind/output/recall_tts_channel.py](meetmind/output/recall_tts_channel.py) — speaks AI responses into meeting via Output Media API
- [cli/recall.py](cli/recall.py) — CLI: `.venv/bin/python -m cli recall "<meeting_url>"`

### Time to Unblock
~1 day (signup + verification)

---

## 2. Google Meet — Media API (Developer Preview)

### What It Is
Google's official API for **real-time audio/video access** to live Google Meet calls via WebRTC.
A bot joins as a visible participant and receives raw audio/video streams.

### Why We Need It
- Native Google Meet integration (no third-party dependency)
- Free during Developer Preview
- Direct access to raw audio streams for custom STT/processing

### Requirements

| Requirement | Details |
|---|---|
| **Google Workspace account** | Business, Enterprise, or Education tier. **Not @gmail.com** |
| **Google Cloud project** | With billing enabled and a project number |
| **Developer Preview enrollment** | Must apply (free, ~2 days to process) |
| **OAuth 2.0 credentials** | For authenticating the bot |

### Critical Constraint
> **During Developer Preview, ALL participants in a test meeting must be enrolled in the Developer Preview Program.** This means every person in the call must have their Workspace account registered.

### Signup Steps

#### Step 1 — Create or confirm Google Workspace account
- Need a business domain (e.g., admin@yourcompany.com)
- If you don't have Workspace: https://workspace.google.com/business/signup
- Plans start at $7/user/month (Business Starter)

#### Step 2 — Create a Google Cloud project
1. Go to: https://console.cloud.google.com/
2. Create a new project (or use an existing one)
3. Note the **Project Number** (not Project ID — it's numeric)
4. Enable the **Google Meet API**: https://console.cloud.google.com/apis/library/meet.googleapis.com
5. Enable billing on the project

#### Step 3 — Apply to Developer Preview Program
1. Fill out this form:
   **https://docs.google.com/forms/d/e/1FAIpQLSd7BiMXXHDlUDkF7G0TSY5zfJbQwFNH3m6K_ZYFi3vCHLFbng/viewform?resourcekey=0-1uHeVg8junj3PPTLNcn7WQ**
2. Provide:
   - Your Google Workspace email
   - Your GCP project number
3. Wait for confirmation email (~2 business days)

#### Step 4 — Set up OAuth 2.0
1. In GCP Console → APIs & Services → Credentials
2. Create OAuth 2.0 Client ID (Desktop app or Web app)
3. Download `client_secret.json`
4. Required scopes:
   - `https://www.googleapis.com/auth/meetings.space.created`
   - `https://www.googleapis.com/auth/meetings.conference.media.readonly`

#### Step 5 — Enroll test participants
- Every person joining a test meeting must also be enrolled via the same form
- Use the add/remove form for additional emails:
  **https://docs.google.com/forms/d/e/1FAIpQLScXoXMKj6pzgLNXzwuA2n4kWfFXgebXO8pJy6aZzH9C4hmw5w/viewform**

### Key Restrictions
- Cannot ship publicly until the API reaches GA
- Cannot grant access to users outside your Workspace domain
- Pre-GA APIs provided "AS IS"
- Reference client is **C++** — we'll need to build a Python wrapper or use Recall.ai instead

### Support
- Google Issue Tracker (dedicated templates)
- Email: workspace-dpp-mod@google.com

### Pricing
- **Free** during Developer Preview
- Post-GA pricing TBD

### What We Need to Build
- WebRTC client in Python (or wrap the C++ reference client)
- OAuth 2.0 token flow
- Audio stream → STT → MeetMind pipeline
- Alternatively: **just use Recall.ai** which already handles Google Meet

### Time to Unblock
~3-5 days (Workspace setup + form + approval + OAuth setup)

---

## 3. Zoom — Realtime Media Streams (RTMS)

### What It Is
Server-side data pipeline that streams **live audio, video, transcripts, and screen share** from Zoom meetings directly to your app. **No bot joins the meeting** — data flows from Zoom's servers.

### Why We Need It
- Best developer experience of all three platforms
- **Already GA** — can ship publicly
- **Python SDK available**: https://github.com/zoom/rtms
- **Built-in diarized transcripts** (who said what, when)
- No bot in the meeting — cleaner UX
- No participant enrollment restrictions

### Requirements

| Requirement | Details |
|---|---|
| **Zoom account** | Business or Enterprise tier (likely required for RTMS) |
| **RTMS enablement** | Must contact Zoom to enable on your account |
| **OAuth app** | Server-to-Server or standard OAuth 2.0 |
| **RTMS scopes** | Added to your Zoom app |

### Signup Steps

#### Step 1 — Ensure you have a Zoom Business/Enterprise account
- Check your plan: https://zoom.us/account
- If on Free/Pro, may need to upgrade
- Pricing: https://zoom.us/pricing (Business starts at $18.32/user/month)

#### Step 2 — Request RTMS enablement
1. Fill out this form:
   **https://www.zoom.com/en/realtime-media-streams/#form**
2. Provide business email and company details
3. Zoom account team will contact you to enable RTMS
4. Timeline: varies — could be days to weeks

#### Step 3 — Create a Zoom app
1. Go to: https://marketplace.zoom.us/
2. Create a Server-to-Server OAuth app (for backend) or OAuth app (for user-level)
3. Add RTMS scopes to the app
4. Note your Client ID, Client Secret, Account ID

#### Step 4 — Develop with RTMS SDK
- Python SDK: https://github.com/zoom/rtms
- `pip install zoom-rtms`
- Receives live audio, video, transcripts via callbacks

### Key Advantage: Built-in Diarized Transcripts
Unlike Google Meet (where we must run our own STT), Zoom RTMS provides **real-time diarized transcripts** — we get "who said what, when" without running Whisper.

### Limitation: One-Way Pipeline
RTMS is **receive-only**. To speak back or show insights:
- Use **Zoom Apps SDK** to show a sidebar panel with live insights
- Use **Zoom Chat API** to send messages to participants
- MeetMind cannot "speak into" a Zoom meeting via RTMS alone

### Pricing
- Must contact Zoom — likely included with Business/Enterprise or requires add-on licensing
- Not self-serve; requires sales engagement

### What We Need to Build
- RTMS event handler (audio + transcript callbacks)
- Integration with MeetMind orchestrator
- Optional: Zoom App for in-meeting sidebar UI

### Time to Unblock
~1-2 weeks (sales engagement + enablement + app setup)

---

## Action Items for Stakeholders

### Immediate (This Week)

| # | Action | Owner | Needs |
|---|---|---|---|
| 1 | **Sign up for Recall.ai** | Engineering | Business email |
| 2 | **Apply to Google Developer Preview** | Workspace Admin | Workspace email + GCP project number |
| 3 | **Submit Zoom RTMS request** | Account Owner | Business email on Zoom form |

### Short-Term (Next 1-2 Weeks)

| # | Action | Depends On | Owner |
|---|---|---|---|
| 4 | Configure Recall.ai API key and test with Google Meet | #1 approved | Engineering |
| 5 | Set up OAuth 2.0 for Google Meet Media API | #2 approved | Engineering |
| 6 | Create Zoom OAuth app and add RTMS scopes | #3 approved | Engineering |

### Medium-Term (2-4 Weeks)

| # | Action | Depends On | Owner |
|---|---|---|---|
| 7 | Build native Google Meet Media API connector | #5 complete | Engineering |
| 8 | Build Zoom RTMS connector | #6 complete | Engineering |
| 9 | Evaluate: Recall.ai vs native connectors for production | #4, #7, #8 | Engineering + Product |

---

## Recommended Priority Order

1. **Recall.ai** (fastest — 1 day to unblock, covers all 3 platforms)
2. **Zoom RTMS** (best long-term — GA, Python SDK, built-in transcripts, no bot)
3. **Google Meet Media API** (most complex — Developer Preview, C++ reference, all-participant enrollment)

---

## Forms & Links Quick Reference

| What | URL |
|---|---|
| Recall.ai Signup | https://us-west-2.recall.ai/auth/signup |
| Google Developer Preview Application | https://docs.google.com/forms/d/e/1FAIpQLSd7BiMXXHDlUDkF7G0TSY5zfJbQwFNH3m6K_ZYFi3vCHLFbng/viewform?resourcekey=0-1uHeVg8junj3PPTLNcn7WQ |
| Google — Add/Remove Emails | https://docs.google.com/forms/d/e/1FAIpQLScXoXMKj6pzgLNXzwuA2n4kWfFXgebXO8pJy6aZzH9C4hmw5w/viewform |
| Google — Add/Remove GCP Projects | https://docs.google.com/forms/d/e/1FAIpQLSebRuwRJzPYpIGAg2HcEhX7uVDjbCvABb2hNsrrTWj9PaPPKw/viewform |
| Google Developer Preview Support | workspace-dpp-mod@google.com |
| Zoom RTMS Request | https://www.zoom.com/en/realtime-media-streams/#form |
| Zoom Marketplace (create app) | https://marketplace.zoom.us/ |
| Zoom RTMS Python SDK | https://github.com/zoom/rtms |
| Google Workspace Signup | https://workspace.google.com/business/signup |
| Google Cloud Console | https://console.cloud.google.com/ |

---

## What's Already Built in MeetMind

| Component | File | Status |
|---|---|---|
| Recall.ai Connector | [meetmind/audio/recall_connector.py](meetmind/audio/recall_connector.py) | Built, needs API key |
| Recall.ai TTS Channel | [meetmind/output/recall_tts_channel.py](meetmind/output/recall_tts_channel.py) | Built, needs API key |
| Recall CLI | [cli/recall.py](cli/recall.py) | Built |
| Vexa Connector | [meetmind/audio/vexa_connector.py](meetmind/audio/vexa_connector.py) | Built, Vexa cloud broken for Google Meet |
| Vexa TTS Channel | [meetmind/output/vexa_tts_channel.py](meetmind/output/vexa_tts_channel.py) | Built |
| Vexa CLI | [cli/vexa.py](cli/vexa.py) | Built |
| LiveKit Connector | [meetmind/audio/connector.py](meetmind/audio/connector.py) | Working (local dev) |
| Config (all keys) | [meetmind/config.py](meetmind/config.py) | Recall + Vexa config ready |
| Dependencies | [pyproject.toml](pyproject.toml) | `recall` and `vexa` optional deps added |
