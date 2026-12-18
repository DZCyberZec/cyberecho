FROM python:3.12.16-slim@sha256:5e2bdb1b0d542d5039cffb8181c65930093949194a65c365dfb1b0fe13a4fa5b
WORKDIR /app
COPY requirements.txt ./
RUN pip install --no-cache-dir --require-hashes -r requirements.txt
COPY *.py config.json ./
COPY static ./static
USER 10001:10001
ENV PYTHONUNBUFFERED=1
EXPOSE 8099
CMD ["python", "/app/server.py"]
