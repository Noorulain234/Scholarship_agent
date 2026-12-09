# ---------- Stage 1: builder (libraries install) ----------
FROM python:3.12-slim AS builder
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir --prefix=/install -r requirements.txt

# ---------- Stage 2: final chhoti image ----------
FROM python:3.12-slim
WORKDIR /app
COPY --from=builder /install /usr/local
COPY agent.py .
ENV PYTHONUNBUFFERED=1
VOLUME /data
CMD ["python", "agent.py"]
