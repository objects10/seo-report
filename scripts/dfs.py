"""Minimal DataForSEO client.

Credentials come from keys.py (DATAFORSEO_LOGIN / DATAFORSEO_PASSWORD) and are passed to curl on stdin,
so they never show up in the process arguments. curl instead of urllib because it trusts the system
certificate store (some networks use a TLS proxy).
"""
import base64
import json
import subprocess

import keys

API = "https://api.dataforseo.com"


def available() -> bool:
    return keys.dataforseo() is not None


def _auth_header() -> str:
    creds = keys.dataforseo()
    if not creds:
        raise RuntimeError("missing DataForSEO credentials (DATAFORSEO_LOGIN / DATAFORSEO_PASSWORD)")
    token = base64.b64encode(f"{creds[0]}:{creds[1]}".encode()).decode()
    return f'header = "Authorization: Basic {token}"\n'


def call(method: str, path: str, data=None) -> dict:
    config = _auth_header() + 'header = "Content-Type: application/json"\n'
    args = ["curl", "-sS", "--max-time", "120", "-X", method, "-K", "-", API + path]
    if data is not None:
        args[1:1] = ["--data-binary", json.dumps(data)]
    out = subprocess.run(args, input=config, capture_output=True, text=True, check=True).stdout
    return json.loads(out)
