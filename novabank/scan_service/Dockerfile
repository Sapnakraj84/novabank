FROM clamav/clamav:stable
RUN apk add --no-cache python3 py3-pip && python3 -m venv /app && /app/bin/pip install --no-cache-dir fastapi "uvicorn[standard]"
COPY app.py /app/app.py
COPY start.sh /start.sh
RUN chmod +x /start.sh
ENV PORT=8080
CMD ["/start.sh"]
