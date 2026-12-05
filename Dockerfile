FROM python:3.12-slim
WORKDIR /app
ENV PYTHONUNBUFFERED=1 PYTHONPATH=/app/src
COPY requirements.txt requirements-pipeline.txt ./
RUN pip install --no-cache-dir -r requirements-pipeline.txt
COPY src ./src
COPY models ./models
RUN useradd --create-home app && mkdir /data && chown app /data
USER app
