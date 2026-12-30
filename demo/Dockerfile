FROM python:3.13-slim
WORKDIR /app
COPY *.py ./
COPY static ./static
COPY demo ./demo
ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1
EXPOSE 8721
CMD ["python", "demo/run.py"]
