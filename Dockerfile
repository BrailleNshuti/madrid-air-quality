FROM python:3.12.12-slim@sha256:f3fa41d74a768c2fce8016b98c191ae8c1bacd8f1152870a3f9f87d350920b7c
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY pipeline.py audit.py sensors.py test_pipeline.py test_sensors.py ./
COPY data/madrid-2024.zip data/madrid-2024.zip
COPY data/synthetic-noise.csv data/synthetic-noise.csv
ENTRYPOINT ["python", "pipeline.py"]
