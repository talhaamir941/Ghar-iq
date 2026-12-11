# Hugging Face Space (Docker). This file and README.md are the only files in the Space:
# the app itself is pulled from GitHub at build time. To deploy new code: Space > Settings > Factory rebuild.
FROM python:3.12-slim

RUN apt-get update && apt-get install -y --no-install-recommends git && rm -rf /var/lib/apt/lists/*
RUN useradd -m -u 1000 user
USER user
ENV HOME=/home/user PATH=/home/user/.local/bin:$PATH PYTHONUNBUFFERED=1 MODEL_TREES=30 MODEL_MIN_LEAF=3
WORKDIR /home/user/app

RUN git clone --depth 1 https://github.com/talhaamir941/Ghar-iq.git .
RUN pip install --no-cache-dir --user -r requirements-render.txt
RUN python train_model.py

EXPOSE 7860
CMD ["gunicorn", "app:app", "--bind", "0.0.0.0:7860", "--workers", "1", "--threads", "4", "--timeout", "120"]
