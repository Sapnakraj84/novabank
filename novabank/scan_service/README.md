# Scan service

Authenticated HTTPS wrapper around ClamAV. NovaBank's `HttpScanRule` calls it and **refuses the upload on any failure**.

    docker build -t novabank-scan scan_service
    docker run -p 8080:8080 -e SCANNER_TOKEN=change-me novabank-scan

Deploy to Cloud Run, Fargate or Fly.io (give it >= 2 GB RAM for the signature database), then set on the API project:
`SCANNER_URL=https://<service-url>` and `SCANNER_TOKEN=<same token>`.
The container is not built or run in this repo's tests; the client side is covered by `tests/unit/test_production_hardening.py`.
