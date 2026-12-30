FROM python:3.15-slim

ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
WORKDIR /app
COPY requirements.txt requirements-mcp.txt ./
RUN pip install --no-cache-dir --root-user-action=ignore -r requirements-mcp.txt
COPY app.py api.py mcp_server.py chains.json ./
COPY cosmos_governance ./cosmos_governance
# What was sent is remembered in /data: mount a volume there to keep it
RUN mkdir /data && chown nobody /data
ENV STATE_FILE=/data/sent.json
USER nobody

ENTRYPOINT ["python"]
CMD ["app.py"]
