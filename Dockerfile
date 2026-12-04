FROM python:3.11-slim-bookworm

WORKDIR /app

ENV PYTHONUNBUFFERED=1
ENV PYTHONDONTWRITEBYTECODE=1

COPY . .

RUN pip install --no-cache-dir .

EXPOSE 27015/tcp

ENTRYPOINT ["python", "-m", "velbustcp"]

CMD ["--settings", "/config/settings.json"]
