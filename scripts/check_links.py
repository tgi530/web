"""Check links in index.html without submitting forms or executing scripts."""
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import unquote, urlsplit, urldefrag, parse_qs
from urllib.request import Request, urlopen
from urllib.error import HTTPError, URLError
from time import sleep
import os
import re
import socket
import sys

ROOT = Path(__file__).resolve().parents[1]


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


def is_zoom_host(host):
    return host == "zoom.us" or host.endswith(".zoom.us")


def check_zoom_invitation(url, local_only=False):
    """Check the invitation structure and DNS, without contacting the meeting."""
    parts = urlsplit(url)
    host = parts.hostname or ""
    if (parts.scheme != "https" or not is_zoom_host(host)
            or parts.username or parts.password or parts.port not in (None, 443)
            or not re.fullmatch(r"/j/[0-9]{9,11}", parts.path)
            or not parse_qs(parts.query).get("pwd") or parts.fragment):
        return "invalid Zoom invitation format"
    if not local_only:
        try:
            socket.getaddrinfo(host, 443, type=socket.SOCK_STREAM)
        except OSError:
            return "Zoom hostname could not be resolved"
    return None


def check_remote(url):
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
    zoom_links = set()
    for link in sorted(page.links):
        parts = urlsplit(link)
        if parts.scheme in ("mailto", "tel", "data"):
            skipped += 1  # Never send messages or place calls.
            if parts.scheme != "data" and not parts.path:
                failures.append(f"Empty {parts.scheme} contact")
            continue
        if parts.scheme in ("http", "https"):
            if is_zoom_host(parts.hostname or ""):
                zoom_links.add(link)
            else:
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
    for url in sorted(zoom_links):
        checked += 1
        error = check_zoom_invitation(url, local_only)
        if error:
            failures.append(f"Zoom meeting invitation: {error}")
        else:
            print("OK Zoom invitation format" + (" and DNS" if not local_only else "") + "; meeting not contacted")
    if not local_only:
        for url in sorted(external):
            checked += 1
            error = check_remote(url)
            if error:
                failures.append(f"{url}: {error} (broken or not verifiable)")
            else:
                print(f"OK {url}")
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
            if zoom_links:
                out.write("\nZoom invitations: format and DNS checked only; actual joining requires manual verification.\n")
    return bool(failures)


if __name__ == "__main__":
    sys.exit(main())
