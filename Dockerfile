# SameShot - one image for the API and the worker threads it runs in-process.
FROM python:3.12-slim

# ffmpeg from apt is smaller and faster than the imageio wheel inside a container.
RUN apt-get update && apt-get install -y --no-install-recommends ffmpeg \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY app.py run.sh ./
COPY sameshot ./sameshot
COPY web ./web
COPY eval ./eval

# Everything user-generated lives here; the compose file mounts a volume on it.
RUN mkdir -p /app/data
VOLUME ["/app/data"]

EXPOSE 8000
CMD ["python", "-m", "uvicorn", "app:app", "--host", "0.0.0.0", "--port", "8000", "--proxy-headers", "--forwarded-allow-ips", "*"]
