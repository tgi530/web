"""Check links in index.html without submitting forms or executing scripts."""
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import unquote, urlsplit, urldefrag, urljoin
from urllib.request import Request, urlopen, build_opener, HTTPRedirectHandler
from urllib.error import HTTPError, URLError
from time import sleep
import os
import sys

ROOT = Path(__file__).resolve().parents[1]
ZOOM_SHORT_LINK = "https://tinyurl.com/530zoom"


class Page(HTMLParser):
    def __init__(self):
        super().__init__()
        self.ids = set()
        self.duplicates = set()
        self.links = set()

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        if element_id := attrs.get("id"):
            if element_id in self.ids:
                self.duplicates.add(element_id)
            self.ids.add(element_id)
        for key in ("href", "src"):
            if value := attrs.get(key):
                self.links.add(value)


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def check_zoom_redirect(url):
    """Follow only HTTPS TinyURL redirects; stop before accessing Zoom."""
    opener = build_opener(NoRedirect())
    current = url
    seen = set()
    for _ in range(5):
        if current in seen:
            return "short-link redirect loop"
        seen.add(current)
        try:
            with opener.open(Request(current, headers={"User-Agent": "TGI530-LinkCheck/1.0"}),
                             timeout=20):
                return "short-link provider returned a landing page; manual verification required"
        except HTTPError as exc:
            if exc.code not in (301, 302, 303, 307, 308):
                return f"HTTP {exc.code} from short-link provider"
            next_url = urljoin(current, exc.headers.get("Location", ""))
            location = urlsplit(next_url)
            host = (location.hostname or "").lower()
            if location.scheme != "https":
                return f"short link uses a non-HTTPS redirect ({host})"
            if host == "zoom.us" or host.endswith(".zoom.us"):
                return None
            if host in ("tinyurl.com", "www.tinyurl.com"):
                current = next_url
                continue
            return f"short link redirects to unexpected host ({host})"
        except (URLError, TimeoutError, OSError, ValueError) as exc:
            return type(exc).__name__
    return "too many redirects at short-link provider"


def check_remote(url):
    if url == ZOOM_SHORT_LINK:
        return check_zoom_redirect(url)
    # GET (not HEAD) catches servers that reject HEAD. Only sample the response.
    # No cookies, scripts, referrer, form submissions or analytics events.
    for attempt in range(3):
        try:
            req = Request(url, headers={"User-Agent": "TGI530-LinkCheck/1.0",
                                         "Range": "bytes=0-511"})
            with urlopen(req, timeout=20) as response:
                sample = response.read(512)
                if urlsplit(url).path.lower().endswith(".pdf") and not sample.startswith(b"%PDF"):
                    return "expected a PDF but received another format"
                return None
        except HTTPError as exc:
            error = f"HTTP {exc.code}"
            if exc.code in (404, 410):
                return error
        except (URLError, TimeoutError, OSError, ValueError) as exc:
            # Avoid printing redirect URLs, which may contain meeting credentials.
            error = type(exc).__name__
        if attempt < 2:
            sleep(2 * (attempt + 1))
    return error


def main():
    local_only = "--local-only" in sys.argv
    page = Page()
    page.feed((ROOT / "index.html").read_text(encoding="utf-8"))
    failures = [f"Duplicate id: {x}" for x in sorted(page.duplicates)]
    skipped = 0
    checked = 0
    external = set()
    for link in sorted(page.links):
        parts = urlsplit(link)
        if parts.scheme in ("mailto", "tel", "data"):
            skipped += 1  # Never send messages or place calls.
            if parts.scheme != "data" and not parts.path:
                failures.append(f"Empty {parts.scheme} contact")
            continue
        if parts.scheme in ("http", "https"):
            external.add(urldefrag(link)[0])
            continue
        if parts.scheme or parts.netloc:
            failures.append(f"Unsupported URL scheme: {parts.scheme or 'relative host'}")
            continue
        checked += 1
        target = (ROOT / unquote(parts.path.lstrip("/"))).resolve() if parts.path else ROOT / "index.html"
        if not target.is_relative_to(ROOT) or not target.exists():
            failures.append(f"Missing local target: {link}")
        elif not parts.path and parts.fragment and unquote(parts.fragment) not in page.ids:
            failures.append(f"Missing anchor: {link}")
    if not local_only:
        for url in sorted(external):
            checked += 1
            error = check_remote(url)
            if error:
                failures.append(f"{url}: {error} (broken or not verifiable)")
            else:
                print(f"OK {url}" + (" (Zoom redirect only; meeting not accessed)" if url == ZOOM_SHORT_LINK else ""))
    else:
        skipped += len(external)
    summary = f"Checked {checked} local/HTTP targets; skipped {skipped} contact/data/offline targets."
    print(summary)
    for failure in failures:
        print(f"ERROR: {failure}")
    if path := os.environ.get("GITHUB_STEP_SUMMARY"):
        with open(path, "a", encoding="utf-8") as out:
            out.write(f"## Website link check\n\n{summary}\n\n")
            out.write("\n".join(f"- {x}" for x in failures) if failures else "All checked targets passed.")
            out.write("\n")
    return bool(failures)


if __name__ == "__main__":
    sys.exit(main())
