"""Put deploy/browser-shim.js into Streamlit's index.html, before Streamlit's own scripts.

Run by the server at every service start (after a deploy, after a dependency reinstall), so the page always carries
the shim of the code that is live. Idempotent: an earlier copy between the markers is replaced.

    .venv/bin/python deploy/inject_browser_shim.py        # from the repo root
"""
from __future__ import annotations

import re
import sys
from pathlib import Path

START, END = "<!-- shopvoice-browser-shim -->", "<!-- /shopvoice-browser-shim -->"


def inject(index: Path, shim: str) -> bool:
    html = index.read_text(encoding="utf-8")
    if START in html and END in html:                                  # drop the previous copy
        html = html[: html.index(START)] + html[html.index(END) + len(END):]
    # ASCII only (\uXXXX escapes), so the text is right whatever encoding the browser assumes.
    shim = shim.encode("ascii", "backslashreplace").decode("ascii")
    block = f"{START}\n<script>\n{shim}\n</script>\n{END}"
    # After <meta charset> (it must stay in the first 1024 bytes of the page), and before Streamlit's module
    # scripts: a classic inline script runs during parsing, module scripts only after it.
    m = re.search(r"<meta\s+charset=[^>]*>", html, re.I)
    if m:
        html = html[: m.end()] + "\n" + block + html[m.end():]
    elif "<head>" in html:
        html = html.replace("<head>", "<head>\n" + block, 1)
    else:
        return False
    index.write_text(html, encoding="utf-8")
    return True


def main() -> int:
    import streamlit

    index = Path(streamlit.__file__).parent / "static" / "index.html"
    shim = (Path(__file__).parent / "browser-shim.js").read_text(encoding="utf-8")
    if "</script>" in shim:
        print("browser-shim.js must not contain '</script>'", file=sys.stderr)
        return 1
    ok = inject(index, shim)
    print(f"browser shim {'injected into' if ok else 'NOT injected (no <head>) into'} {index}")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
