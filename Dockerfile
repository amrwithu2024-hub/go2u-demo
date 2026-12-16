FROM python:3.11-slim
WORKDIR /app
COPY . /app
ENV STATIC_DIR=/app PORT=8000 DATABASE_PATH=/app/data/go2u.db ADMIN_USERNAME=admin ADMIN_PASSWORD=admin123456
RUN python3 seed.py || true
EXPOSE 8000
CMD ["python3", "server.py"]
