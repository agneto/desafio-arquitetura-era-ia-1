"""Healthcheck do serviço gateway: proxy vivo e chaves já criadas."""
import os
import sys
import urllib.request

if not os.path.exists("/tmp/keys-ready"):
    sys.exit(1)
urllib.request.urlopen("http://127.0.0.1:4000/health/liveliness", timeout=3).close()
