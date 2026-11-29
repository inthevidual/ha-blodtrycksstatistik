#!/usr/bin/with-contenv bashio
bashio::log.info "Starting Blodtrycksstatistik..."
cd /app
exec python3 /app/server.py
