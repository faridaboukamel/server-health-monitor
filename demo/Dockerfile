FROM python:3.13-slim
COPY service.py /app/service.py
RUN useradd --create-home app && mkdir /certs && chown app /certs
USER app
ENV PYTHONUNBUFFERED=1
HEALTHCHECK --interval=2s --timeout=5s \
    CMD ["python", "-c", "import urllib.request as u; u.urlopen('http://localhost:8080/')"]
CMD ["python", "/app/service.py"]
