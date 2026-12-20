"""Collecte limitée et reprise sur le cache HTML local."""
import argparse
import fcntl
from html.parser import HTMLParser
import json
from pathlib import Path
import re
import time
from urllib.parse import urljoin, urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener

INDEX = "https://antiquepianoshop.com/online-museum/"
HOST = urlsplit(INDEX).netloc
_PAGE = re.compile(r"/online-museum/([a-z0-9][a-z0-9-]*)/")
_MAX_BYTES = 5_000_000


def page_url(value):
    parsed = urlsplit(urljoin(INDEX, value))
    path = parsed.path.rstrip("/") + "/"
    if parsed.scheme == "https" and parsed.netloc == HOST and _PAGE.fullmatch(path):
        return f"https://{HOST}{path}"
    return None


class _Links(HTMLParser):
    def __init__(self):
        super().__init__()
        self.urls = {}

    def handle_starttag(self, tag, attrs):
        if tag == "a":
            url = page_url(dict(attrs).get("href") or "")
            if url:
                self.urls[url] = None


class _NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


def _read(url, destination, cache):
    with (cache / ".last-request").open("a+", encoding="ascii") as stamp:
        fcntl.flock(stamp, fcntl.LOCK_EX)
        if destination.exists():
            return False
        stamp.seek(0)
        last = float(stamp.read().strip() or 0)
        time.sleep(max(0, 3 - (time.time() - last)))
        stamp.seek(0)
        stamp.truncate()
        stamp.write(str(time.time()))
        stamp.flush()
        request = Request(url, headers={"User-Agent": "Datation/1.0", "Accept": "text/html"})
        with build_opener(_NoRedirect()).open(request, timeout=30) as response:
            if response.headers.get_content_type() != "text/html":
                raise ValueError("Le serveur n’a pas retourné une page HTML")
            data = response.read(_MAX_BYTES + 1)
        if len(data) > _MAX_BYTES:
            raise ValueError("Page hors limite de taille")
        temp = destination.with_suffix(".part")
        temp.write_bytes(data)
        temp.replace(destination)
        return True


def fetch(cache: Path, limit: int):
    if limit < 1:
        raise ValueError("--limit doit être positif")
    cache.mkdir(parents=True, mode=0o700, exist_ok=True)
    started = time.monotonic()
    index = cache / "index.html"
    _read(INDEX, index, cache)
    links = _Links()
    links.feed(index.read_text(encoding="utf-8", errors="replace"))
    if not links.urls:
        raise ValueError("Aucune page de fabricant dans l’index")
    pages = []
    for url in list(links.urls)[:limit]:
        filename = _PAGE.fullmatch(urlsplit(url).path)[1] + ".html"
        downloaded = _read(url, cache / filename, cache)
        pages.append(dict(url=url, file=filename, downloaded=downloaded))
    manifest = dict(index_pages=len(links.urls), seconds=round(time.monotonic() - started, 2), pages=pages)
    (cache / "manifest.json").write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
    return manifest


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--cache", type=Path, required=True)
    cli.add_argument("--limit", type=int, default=20)
    args = cli.parse_args()
    try:
        report = fetch(args.cache, args.limit)
    except Exception as exc:
        cli.exit(1, f"Collecte interrompue ({type(exc).__name__}). Les pages en cache sont conservées.\n")
    print(json.dumps({key: value for key, value in report.items() if key != "pages"}
                     | {"pages": len(report["pages"]), "downloads": sum(p["downloaded"] for p in report["pages"])}))
