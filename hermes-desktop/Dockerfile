FROM python:3.12-slim-bookworm
RUN apt-get update && apt-get install -y --no-install-recommends chromium xvfb x11vnc openbox novnc websockify fonts-dejavu ca-certificates && rm -rf /var/lib/apt/lists/*
RUN pip install --no-cache-dir aiohttp==3.13.3 && useradd --create-home --uid 1000 hermes
COPY . /opt/desktop
RUN mkdir -p /etc/chromium/policies/managed && cp /opt/desktop/policies.json /etc/chromium/policies/managed/msw.json && chown -R hermes:hermes /opt/desktop
USER hermes
WORKDIR /opt/desktop
ENV DISPLAY=:99 PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
CMD ["python","server.py"]
