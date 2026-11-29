import hashlib
import ipaddress
import os
import socket
from urllib.parse import urlparse

from . import config

EXT = {"image/jpeg": ".jpg", "image/png": ".png", "image/webp": ".webp", "image/gif": ".gif"}


def public_host(url):
    p = urlparse(url)
    if p.scheme not in ("http", "https") or not p.hostname:
        return False
    try:
        infos = socket.getaddrinfo(p.hostname, None)
    except socket.gaierror:
        return False
    return all(ipaddress.ip_address(i[4][0]).is_global for i in infos)


def existing(key):
    for ext in EXT.values():
        if os.path.exists(os.path.join(config.IMAGE_DIR, key + ext)):
            return f"{config.IMAGE_REL}/{key}{ext}"
    return None


def save(fetcher, url, source):
    if not url or not public_host(url):
        return None
    key = f"{source}_{hashlib.sha1(url.encode()).hexdigest()[:16]}"
    found = existing(key)
    if found:
        return found
    try:
        data, ctype = fetcher.get_image(url)
    except Exception:
        return None
    ext = EXT.get(ctype)
    if not data or not ext:
        return None
    os.makedirs(config.IMAGE_DIR, exist_ok=True)
    with open(os.path.join(config.IMAGE_DIR, key + ext), "wb") as fh:
        fh.write(data)
    return f"{config.IMAGE_REL}/{key}{ext}"
