# Shellsort AI Assistant

Explore Shellsort Technologies’ services, get a sample project estimate, and request a consultation through a chat. Start by describing what you want to build in your own words.

> **Demo status**
>
> Estimates use placeholder rates. The app saves follow-up and consultation requests to SQLite for review.

## Try a conversation

1. **Find a service.** “We need a mobile app for field staff to record site visits. Which service fits?”
2. **Get a sample estimate.** “What might a standard app with user accounts and an admin panel cost?”
3. **Share your project.** “I’d like the team to review this.” For a demo, use fictional contact details when the assistant asks, then explicitly approve saving them.
4. **Request a consultation.** Give a preferred date and time window. The app records your preference for review.

You can also ask about Shellsort’s services, past work, technologies, or published contact details.

## How it works

The browser sends each message to a FastAPI server. The server gives a language model the recent conversation and a set of tools. The model can ask a follow-up question or choose a tool, and the server executes it. Tool results give the model company information, an estimate, or the outcome of a requested action.

- **Company information.** The `list_services` and `search_knowledge` tools read from a searchable set of [curated company information](backend/data/knowledge). The app uses this content during chat.
- **Sample estimates.** The `estimate_scope` tool calculates a range using [demo pricing rules](backend/data/pricing.yaml) and the selected service, complexity, and features.
- **Follow-up requests.** The `capture_lead` and `request_consultation` tools validate and save details in SQLite. A consultation request records a preferred time. A team member would arrange the meeting separately.

The app uses a browser frontend built with HTML, CSS, and JavaScript, a Python backend, and an OpenAI-compatible chat API with tool calling. It serves the frontend and API from a single web service.

## Run locally

You’ll need Python 3.10 or newer and access to a chat model that supports tool calling. From the repository root, run these commands in PowerShell:

```powershell
Set-Location backend
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
```

Create a file named `.env` in the current `backend` directory using the fields below. Replace the placeholders with your provider settings. Keep the key in your local environment or hosting dashboard.

```dotenv
LLM_API_KEY=your-provider-key
LLM_BASE_URL=your-openai-compatible-base-url
LLM_MODEL=your-tool-capable-model
ESTIMATOR_ENABLED=true
```

```powershell
.\.venv\Scripts\python.exe -m uvicorn app.main:app --host 127.0.0.1 --port 8000
```

Open [the chat](http://127.0.0.1:8000/) and ask “What services do you offer?” A live response confirms the model connection.

For Docker, create the same environment file, then run `docker compose up --build` from the repository root. The app opens at the same address.

## Hosting the demo

The root [Dockerfile](Dockerfile) packages the chat and API together. For a Docker web service on Render, use the repository root as the build context, add the provider settings in the hosting dashboard, set `PORT=8000`, and use `/ready` as the health check path. Set `ESTIMATOR_ENABLED=true` to show the sample estimator.

On hosting with an ephemeral filesystem, saved conversations and requests can be cleared on restart. Use fictional details in shared demos. Transcript retention is controlled by `RETENTION_DAYS`. An operator can enable protected lead review by setting `ADMIN_API_KEY`.
