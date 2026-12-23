#!/bin/sh
# Sobe o LiteLLM Proxy e, quando ele estiver no ar, cria ou atualiza as chaves de gateway/keys.yaml.
# O healthcheck do serviço só fica verde depois das chaves criadas (arquivo /tmp/keys-ready).
set -e
rm -f /tmp/keys-ready
litellm --config /gateway/config.yaml --port 4000 &
proxy=$!
python /gateway/bootstrap_keys.py
wait "$proxy"
