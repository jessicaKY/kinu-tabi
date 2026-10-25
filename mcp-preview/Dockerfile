FROM asia-east1-docker.pkg.dev/project-b089868a-2341-4678-b6d/kinu-mcp-test/transport@sha256:5adcd7b169e03f4d1f9e24c06611489a6a138f7ca597def22473b4de0c46342f
WORKDIR /app
COPY backend/app/outfit_picker.py backend/app/outfit_picker.html ./app/
COPY mcp-preview/ ./mcp-preview/
ENV PYTHONPATH=/app PORT=8001 PYTHONUNBUFFERED=1
CMD ["python", "/app/mcp-preview/preview_server.py"]
