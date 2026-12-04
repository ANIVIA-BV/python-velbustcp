FROM python:3.11-slim-bookworm

WORKDIR /app

ENV PYTHONUNBUFFERED=1
ENV PYTHONDONTWRITEBYTECODE=1

COPY pyproject.toml setup.py setup.cfg ./
COPY src/ src/

RUN pip install --no-cache-dir . && python -m velbustcp --help

EXPOSE 27015/tcp

ENTRYPOINT ["python", "-m", "velbustcp"]

CMD ["--settings", "/config/settings.json"]
