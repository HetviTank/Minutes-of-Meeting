From python:3.11.3-slim-bullseye

WORKDIR /app
COPY . /app
RUN pip install -r requirements.txt