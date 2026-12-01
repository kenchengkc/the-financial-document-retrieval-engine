"""Check local links on prose-only changes and tell CI which jobs to run."""

from __future__ import annotations

import re
import subprocess
import sys
from pathlib import Path
from urllib.parse import unquote, urlsplit

# Research specifications, benchmarks and runbooks get the full suite.
PROSE_FILES = {"README.md", "CONTRIBUTING.md", "docs/README.md", "docs/architecture/system.md"}


def docs_only(base: str, head: str) -> bool:
    if not base:
        return False
    diff = subprocess.run(
        ["git", "diff", "--name-status", "--no-renames", "-z", base, head, "--"],
        capture_output=True,
    )
    if diff.returncode or not diff.stdout:
        return False
    fields = diff.stdout.decode("utf-8", "surrogateescape").rstrip("\0").split("\0")
    return all(
        status == "M" and name in PROSE_FILES
        for status, name in zip(fields[::2], fields[1::2], strict=True)
    )


def check_local_links() -> None:
    for filename in sorted(PROSE_FILES):
        doc = Path(filename)
        if not doc.exists():
            continue
        for link in re.findall(r"\]\(([^\s)]+)\)", doc.read_text(encoding="utf-8")):
            url = urlsplit(link)
            if url.scheme or url.netloc:
                continue
            target = doc.parent / unquote(url.path) if url.path else doc
            if not target.exists():
                raise SystemExit(f"{doc}: missing link target {link}")
            if url.fragment and target.suffix == ".md":
                headings = re.findall(r"^#{1,6}\s+(.+)$", target.read_text(encoding="utf-8"), re.M)
                anchors = {re.sub(r"[^\w -]", "", h.lower()).replace(" ", "-") for h in headings}
                if unquote(url.fragment) not in anchors:
                    raise SystemExit(f"{doc}: missing heading {link}")


if __name__ == "__main__":
    lightweight = docs_only(*sys.argv[1:])
    if lightweight:
        check_local_links()
    print(f"docs_only={str(lightweight).lower()}")
