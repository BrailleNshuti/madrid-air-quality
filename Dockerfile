FROM python:3.12.12-slim
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY pipeline.py audit.py test_pipeline.py ./
COPY data/madrid-2024.zip data/madrid-2024.zip
ENTRYPOINT ["python", "pipeline.py"]
