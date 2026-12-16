FROM python:3.13-slim
WORKDIR /app
COPY worker/requirements.txt /app/worker/requirements.txt
RUN --mount=type=secret,id=ca_bundle,target=/etc/ssl/certs/ca-certificates.crt python -m pip install --cert /etc/ssl/certs/ca-certificates.crt --no-cache-dir -r worker/requirements.txt
COPY --chmod=0644 worker/*.py /app/worker/
USER 65534:65534
CMD ["python", "-m", "worker", "--shadow"]
