# syntax=docker/dockerfile:1
FROM python:3.11-slim

WORKDIR /app
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1

COPY requirements.txt .
RUN --mount=type=cache,target=/root/.cache/pip pip install --default-timeout=120 --retries 6 -r requirements.txt

# Optional provider packages, e.g. LLM_EXTRAS="langchain-openai langchain-anthropic" in .env
ARG LLM_EXTRAS=""
RUN --mount=type=cache,target=/root/.cache/pip if [ -n "$LLM_EXTRAS" ]; then pip install --default-timeout=120 --retries 6 $LLM_EXTRAS; fi

COPY app ./app

EXPOSE 8000
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000"]
