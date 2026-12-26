FROM python:3.12-alpine

WORKDIR /app

RUN pip install --no-cache-dir mutagen

COPY server.py /app/server.py
COPY public /app/public

ENV OWNTONE_URL=http://127.0.0.1:3689
ENV PORT=3690
ENV PUBLIC_DIR=/app/public
ENV DATA_DIR=/data

VOLUME ["/data"]
EXPOSE 3690

HEALTHCHECK --interval=30s --timeout=5s --start-period=5s --retries=3 \
  CMD wget -q -O /dev/null http://127.0.0.1:${PORT}/health || exit 1

CMD ["python3", "/app/server.py"]
