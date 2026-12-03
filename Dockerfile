FROM python:3.12-slim
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PLAYWRIGHT_BROWSERS_PATH=/opt/browsers
WORKDIR /app
COPY requirements.lock pyproject.toml README.md LICENSE ./
# Playwright's bundled Node.js needs libatomic before it can install Chromium.
RUN apt-get update \
    && apt-get install -y --no-install-recommends libatomic1 \
    && rm -rf /var/lib/apt/lists/*
RUN pip install --no-cache-dir -r requirements.lock && python -m playwright install --with-deps chromium
COPY src ./src
COPY scripts/run_demo.py ./scripts/run_demo.py
RUN pip install --no-deps . && useradd --create-home agent && chmod -R a+rX /opt/browsers
USER agent
CMD ["python", "scripts/run_demo.py", "--out", "/tmp/workflow-demo.json"]
