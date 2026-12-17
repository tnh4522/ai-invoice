# Lightweight CPU-only production image for Pure-AI Local KIE Invoice Intake & Review
# Build: docker build -t ai-invoice-kie:v2 .
# Run:   docker run --rm -p 8000:8000 -v ${PWD}/artifacts/models:/app/artifacts/models ai-invoice-kie:v2
FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    INVOICE_INTAKE_HOST=0.0.0.0 \
    INVOICE_INTAKE_PORT=8000 \
    INVOICE_INTAKE_PROVIDER=local_ai

WORKDIR /app

RUN apt-get update && apt-get install -y --no-install-recommends \
    libgl1 libglib2.0-0 libgomp1 \
    && rm -rf /var/lib/apt/lists/*

COPY requirements.txt constraints.txt requirements-inference.txt ./
RUN pip install --no-cache-dir -r requirements.txt -c constraints.txt \
    && pip install --no-cache-dir -r requirements-inference.txt

COPY invoice_intake ./invoice_intake
COPY static ./static
COPY demo ./demo
COPY reports ./reports
COPY scripts ./scripts

RUN mkdir -p data artifacts/models

EXPOSE 8000
CMD ["python", "-m", "invoice_intake"]
