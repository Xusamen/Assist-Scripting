# ══════════════════════════════════════════════════════════════════════════════
#  Assist-Scripting — VERSION GEMINI
#  Base : python:3.11-slim | Port : 8501
# ══════════════════════════════════════════════════════════════════════════════

FROM python:3.11-slim

LABEL description="Assist-Scripting - Google Gemini edition"
LABEL version="3.0.0"

ENV PYTHONDONTWRITEBYTECODE=1
ENV PYTHONUNBUFFERED=1
ENV GIT_REPO_URL=""
ENV GIT_TOKEN=""
ENV GEMINI_API_KEY=""
ENV GEMINI_MODEL="gemini-2.5-flash"

RUN apt-get update && apt-get install -y --no-install-recommends \
    git curl \
    && apt-get clean && rm -rf /var/lib/apt/lists/*

WORKDIR /app

COPY requirements.txt .
RUN pip install --no-cache-dir --upgrade pip \
    && pip install --no-cache-dir -r requirements.txt

COPY app.py git_logic.py ai_engine.py ./

RUN mkdir -p /root/.streamlit
COPY streamlit_config.toml /root/.streamlit/config.toml

EXPOSE 8501

HEALTHCHECK --interval=30s --timeout=10s --start-period=15s --retries=3 \
    CMD curl -f http://localhost:8501/_stcore/health || exit 1

CMD ["streamlit", "run", "app.py", \
     "--server.port=8501", "--server.address=0.0.0.0", \
     "--server.headless=true", "--browser.gatherUsageStats=false"]
