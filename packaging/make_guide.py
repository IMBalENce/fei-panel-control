"""Turns README.md and docs/ into web pages, for people without a Markdown reader.

Also puts the license beside them.
"""

import re
import shutil
import sys
from pathlib import Path

import markdown

ROOT = Path(__file__).resolve().parent.parent
STYLE = """body{font:16px/1.55 system-ui,sans-serif;max-width:860px;margin:32px auto;padding:0 20px;color:#1f2a2e}
table{border-collapse:collapse;display:block;overflow-x:auto}th,td{border:1px solid #c5ced2;padding:5px 10px;text-align:left}
th{background:#eef2f4}code,pre{font-family:Consolas,monospace;background:#eef2f4}code{padding:1px 4px}
pre{padding:10px;overflow-x:auto}pre code{padding:0}blockquote{border-left:4px solid #0b6b7a;margin:16px 0;padding:2px 16px;background:#eef2f4}"""
PAGES = {"README.md": "Read me first.html", "docs/SETTINGS.md": "Settings.html", "docs/SIGNALS.md": "Panel signals.html"}


def main(target):
    target.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(ROOT / "LICENSE", target / "LICENSE.txt")
    for source, name in PAGES.items():
        text = (ROOT / source).read_text(encoding="utf-8")
        for other, page in PAGES.items():
            text = re.sub(rf"\]\((docs/)?{re.escape(Path(other).name)}\)", f"]({page.replace(' ', '%20')})", text)
        text = text.replace("](LICENSE)", "](LICENSE.txt)")
        text = re.sub(r"!\[[^\]]*\]\([^)]*\)\n+", "", text)  # The pictures stay online.
        text = re.sub(r"(?<![(\[<`])(https?://[^\s)|]+[\w/])", r"<\1>", text)
        body = markdown.markdown(text, extensions=["tables", "sane_lists"])
        title = text.splitlines()[0].lstrip("# ")
        (target / name).write_text(
            f'<!doctype html><html lang="en"><meta charset="utf-8"><meta name="viewport" content="width=device-width">'
            f"<title>{title}</title><style>{STYLE}</style>{body}</html>\n", encoding="utf-8")


main(Path(sys.argv[1]))
