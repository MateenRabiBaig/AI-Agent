# Shellsort AI Assistant

A conversational assistant for Shellsort Technologies. Describe what you want to build, explore relevant services, get a sample project estimate, and request a follow-up or consultation.

## Features

- Answers questions about Shellsort’s services, past projects, and contact details.
- Calculates sample effort and cost ranges based on project scope.
- Records follow-up requests with consent and captures preferred consultation times.

## Folder structure

```text
backend/app/       FastAPI server and assistant tools
backend/data/      Company knowledge and sample pricing
backend/tests/     Backend tests
frontend/public/   Chat interface
frontend/tests/    Frontend tests
```

## Run commands

Set `LLM_API_KEY`, `LLM_BASE_URL`, and `LLM_MODEL` in `backend/.env`.

```sh
cd backend
python -m pip install -r requirements.txt
python -m uvicorn app.main:app
```

Open [http://127.0.0.1:8000](http://127.0.0.1:8000).
