FROM python:3.13-slim
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY monitor monitor
COPY config.yml .
# Run as an ordinary user that owns only the data folder.
RUN useradd --create-home app && mkdir /data && chown app /data
USER app
ENV PYTHONUNBUFFERED=1 DB_PATH=/data/monitor.db HOST=0.0.0.0
EXPOSE 8000
HEALTHCHECK --interval=10s --timeout=3s --start-period=10s \
    CMD ["python", "-c", "import urllib.request as u; u.urlopen('http://localhost:8000/healthz')"]
ENTRYPOINT ["python", "-m", "monitor"]
CMD ["run"]
