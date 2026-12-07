#!/bin/sh
# Start clamd (the base image's entrypoint does this), wait until it answers, then serve HTTP.
/init &
until echo PING | nc -w 2 127.0.0.1 3310 2>/dev/null | grep -q PONG; do sleep 2; done
cd /app && exec /app/bin/uvicorn app:app --host 0.0.0.0 --port "${PORT}"
