FROM python:3.11-slim
WORKDIR /app
COPY . /app
ENV STATIC_DIR=/app PORT=8000 DATABASE_PATH=/app/go2u.db ADMIN_USERNAME=admin
EXPOSE 8000
CMD ["python3", "server.py"]
