FROM debian:bookworm-slim
RUN apt-get update \
 && apt-get install -y --no-install-recommends python3 python3-pil python3-websocket fonts-dejavu-core tzdata \
 && rm -rf /var/lib/apt/lists/*
COPY screen.py trofeo.py /app/
CMD ["python3", "-u", "/app/screen.py"]
