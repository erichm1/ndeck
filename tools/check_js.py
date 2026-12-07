"""Syntax-check the JavaScript inside the manager's page (server/deck/templates/deck/index.html).

Each inline <script> (no src=, not JSON) is written to a temporary .js file and checked with
`node --check`. Used by CI; run it locally with Node.js installed:
    python tools/check_js.py            (or set NODE=path/to/node)
"""
import os
import re
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
PAGES = [ROOT / "server" / "deck" / "templates" / "deck" / "index.html",
         ROOT / "server" / "deck" / "templates" / "deck" / "remote.html"]
SCRIPT = re.compile(r"<script(?P<attrs>[^>]*)>(?P<body>.*?)</script>", re.S | re.I)


def main():
    node = os.environ.get("NODE", "node")
    failed = 0
    for page in PAGES:
        html = page.read_text(encoding="utf-8")
        for n, m in enumerate(SCRIPT.finditer(html), 1):
            attrs = m["attrs"].lower()
            if "src=" in attrs or "json" in attrs or not m["body"].strip():
                continue
            line = html.count("\n", 0, m.start("body")) + 1
            with tempfile.NamedTemporaryFile("w", suffix=".js", delete=False, encoding="utf-8") as f:
                f.write("\n" * (line - 1) + m["body"])      # keep the page's line numbers in errors
            try:
                r = subprocess.run([node, "--check", f.name], capture_output=True, text=True)
            finally:
                os.unlink(f.name)
            rel = page.relative_to(ROOT)
            if r.returncode:
                failed += 1
                print(f"FAIL {rel} script #{n} (line {line}):\n{r.stderr.strip()}\n")
            else:
                print(f"ok   {rel} script #{n} (line {line})")
    sys.exit(1 if failed else 0)


if __name__ == "__main__":
    main()
