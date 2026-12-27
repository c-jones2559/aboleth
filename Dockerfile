FROM python:3.13-slim
WORKDIR /app
COPY server.py store.py stats.py trends.py achievements.py collect.py ./
COPY static ./static
ENV ABOLETH_DIARY=/diary PYTHONUNBUFFERED=1
EXPOSE 8721
CMD ["python", "server.py"]
