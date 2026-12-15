FROM ubuntu:24.04
ARG DEBIAN_FRONTEND=noninteractive
RUN apt-get update && apt-get install -y --no-install-recommends \
    asterisk asterisk-modules python3 python3-cryptography ca-certificates gosu \
    && rm -rf /var/lib/apt/lists/*
# Full Python stdlib is required (hmac, sqlite3, secrets, HTTP server).
# Fail the Docker build immediately if the interpreter is incomplete.
RUN /usr/bin/python3 -c 'import hmac, hashlib, secrets, sqlite3, http.server, ssl, xml.etree.ElementTree; from cryptography.fernet import Fernet'
COPY app/app.py /opt/blf/app.py
COPY app/notify_dial.py /opt/blf/notify_dial.py
COPY templates/source-yealinkT4x.ph.xml /opt/blf/templates/source-yealinkT4x.ph.xml
COPY templates/source-yealinkT7X.ph.xml /opt/blf/templates/source-yealinkT7X.ph.xml
COPY config/modules.conf /etc/asterisk/modules.conf
COPY scripts/entrypoint.sh /usr/local/bin/blf-entrypoint
RUN chmod 0755 /usr/local/bin/blf-entrypoint && chmod 0644 /opt/blf/notify_dial.py /opt/blf/app.py /opt/blf/templates/source-yealinkT4x.ph.xml /opt/blf/templates/source-yealinkT7X.ph.xml
ENTRYPOINT ["/usr/local/bin/blf-entrypoint"]
