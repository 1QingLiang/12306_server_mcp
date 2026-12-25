FROM python:3.12-slim
WORKDIR /app
ENV PYTHONUNBUFFERED=1 DB_PATH=/data/tasks.db
COPY requirements.txt ./
RUN pip install --no-cache-dir -r requirements.txt
COPY *.py ./
VOLUME ["/data"]
EXPOSE 8000
CMD ["uvicorn","service:app","--host","0.0.0.0","--port","8000","--no-access-log"]
