FROM ghcr.io/home-assistant/base:3.24
RUN apk add --no-cache python3
COPY server.py export.py /app/
COPY web /app/web
CMD [ "python3", "-u", "/app/server.py" ]
