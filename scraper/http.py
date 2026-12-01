import random
import time
import urllib.robotparser
from urllib.parse import urlparse

import requests

from . import config


class Blocked(Exception):
    pass


class Disallowed(Exception):
    pass


BLOCK_MARKERS = (
    "Enter the characters you see below",
    "Type the characters you see in this image",
    "validateCaptcha",
    "api-services-support@amazon.com",
    "px-captcha",
    "Are you a human",
    "Attention Required! | Cloudflare",
)


class Fetcher:
    def __init__(self, delay=None, user_agent=None):
        self.delay = config.DELAY if delay is None else delay
        self.ua = user_agent or config.USER_AGENT
        self.session = requests.Session()
        self.session.headers.update(
            {
                "User-Agent": self.ua,
                "Accept": "text/html,application/xhtml+xml,image/*;q=0.8,*/*;q=0.5",
                "Accept-Language": "en-US,en;q=0.9",
            }
        )
        self.last = {}
        self.robots = {}

    def crawl_delay(self, host):
        for root, rp in self.robots.items():
            if urlparse(root).netloc == host:
                try:
                    return float(rp.crawl_delay(self.ua) or rp.crawl_delay("*") or 0)
                except (TypeError, ValueError):
                    return 0.0
        return 0.0

    def pause(self, host):
        base = max(self.delay, self.crawl_delay(host))
        gap = base + random.uniform(0, base * 0.3)
        elapsed = time.time() - self.last.get(host, 0)
        if elapsed < gap:
            time.sleep(gap - elapsed)
        self.last[host] = time.time()

    def parser_for(self, url):
        p = urlparse(url)
        root = f"{p.scheme}://{p.netloc}"
        if root not in self.robots:
            rp = urllib.robotparser.RobotFileParser()
            try:
                r = self.session.get(root + "/robots.txt", timeout=config.TIMEOUT)
                if r.status_code in (401, 403):
                    rp.disallow_all = True
                elif r.status_code >= 400:
                    rp.allow_all = True
                else:
                    rp.parse(r.text.splitlines())
            except requests.RequestException:
                rp.allow_all = True
            self.robots[root] = rp
        return self.robots[root]

    def allowed(self, url):
        return self.parser_for(url).can_fetch(self.ua, url)

    def get_html(self, url):
        if not self.allowed(url):
            raise Disallowed(url)
        self.pause(urlparse(url).netloc)
        r = self.session.get(url, timeout=config.TIMEOUT)
        if r.status_code in (403, 429, 503):
            raise Blocked(f"{r.status_code} from {urlparse(url).netloc}")
        r.raise_for_status()
        head = r.text[:30000]
        if any(m in head for m in BLOCK_MARKERS):
            raise Blocked(f"bot check from {urlparse(url).netloc}")
        return r.text

    def get_image(self, url):
        self.pause(urlparse(url).netloc)
        with self.session.get(url, timeout=config.TIMEOUT, stream=True) as r:
            r.raise_for_status()
            ctype = r.headers.get("Content-Type", "").split(";")[0].strip().lower()
            data = b""
            for chunk in r.iter_content(65536):
                data += chunk
                if len(data) > config.MAX_IMAGE_BYTES:
                    return None, ctype
        return data, ctype
