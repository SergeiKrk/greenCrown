"""Check generated static SEO basics: python3 hosting/check_seo.py [dist]."""

import sys
import xml.etree.ElementTree as ET
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import unquote, urljoin, urlsplit

BASE = "https://green-crown.ru/"


class Page(HTMLParser):
    def __init__(self):
        super().__init__()
        self.title = self.description = None
        self.canonicals = []
        self.h1 = 0
        self.links = []
        self.noindex = False
        self.in_title = False

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        if tag == "title":
            self.in_title = True
        if tag == "h1":
            self.h1 += 1
        if tag == "meta":
            if a.get("name", "").lower() == "description":
                self.description = a.get("content", "").strip()
            if (
                a.get("name", "").lower() == "robots"
                and "noindex" in a.get("content", "").lower()
            ):
                self.noindex = True
        if tag == "link" and "canonical" in a.get("rel", "").lower().split():
            self.canonicals.append(a.get("href", ""))
        if tag == "a" and a.get("href"):
            self.links.append(a["href"])

    def handle_endtag(self, tag):
        if tag == "title":
            self.in_title = False

    def handle_data(self, data):
        if self.in_title:
            self.title = (self.title or "") + data


def main(root):
    errors = []
    seen_titles = {}
    seen_desc = {}
    pages = {}

    def local_file(path):
        target = root / unquote(path).lstrip("/")
        if ".." in target.parts:
            raise ValueError(f"Invalid path: {path}")
        return target / "index.html" if path.endswith("/") else target

    def urls(file):
        tree = ET.parse(file)
        for entry in tree.findall("./*/{*}loc"):
            url = (entry.text or "").strip()
            if not url.startswith(BASE) or url != urljoin(BASE, urlsplit(url).path):
                raise ValueError(f"Expected a production URL in {file}: {url}")
            yield url

    try:
        locations = []
        for sitemap in urls(root / "sitemap-index.xml"):
            locations.extend(urls(local_file(urlsplit(sitemap).path)))
    except (OSError, ET.ParseError, ValueError) as e:
        print(f"FAIL sitemap: {e}")
        return 1
    if BASE not in locations or len(set(locations)) != len(locations):
        errors.append("Sitemap must contain the homepage and no duplicate URLs")
    for loc in locations:
        file = local_file(urlsplit(loc).path)
        if not file.is_file():
            errors.append(f"sitemap target missing: {loc}")
            continue
        page = Page()
        try:
            page.feed(file.read_text(encoding="utf-8"))
        except (OSError, UnicodeError) as e:
            errors.append(f"{loc}: {e}")
            continue
        pages[loc] = page
        for label, value, seen in (
            ("title", page.title, seen_titles),
            ("description", page.description, seen_desc),
        ):
            value = (value or "").strip()
            if not value:
                errors.append(f"{loc}: missing {label}")
            elif value in seen:
                errors.append(f"duplicate {label}: {loc} and {seen[value]}")
            else:
                seen[value] = loc
        if page.canonicals != [loc]:
            errors.append(f"{loc}: canonical should be {loc}")
        if page.noindex:
            errors.append(f"{loc}: robots noindex")
        if page.h1 != 1:
            errors.append(f"{loc}: expected one h1, got {page.h1}")

    graph = {u: set() for u in pages}
    for loc, page in pages.items():
        for href in page.links:
            target = urlsplit(urljoin(loc, href))
            if target.scheme not in ("http", "https") or target.netloc not in (
                "",
                urlsplit(BASE).netloc,
            ):
                continue
            dest = target.path or "/"
            file = local_file(dest)
            if file.is_dir():
                errors.append(f"internal page link lacks trailing slash: {href}")
                continue
            if not file.is_file():
                errors.append(f"broken internal link: {href}")
                continue
            normalized = urljoin(BASE, dest)
            if normalized in graph:
                graph[loc].add(normalized)
    reached = set()
    todo = [BASE]
    while todo:
        u = todo.pop()
        if u in reached:
            continue
        reached.add(u)
        todo.extend(graph.get(u, ()))
    errors.extend(
        f"not reachable from homepage: {u}" for u in sorted(set(graph) - reached)
    )
    if errors:
        errors = list(dict.fromkeys(errors))
        print(f"SEO checks failed ({len(errors)} findings):")
        print("\n".join(f"- {e}" for e in errors[:80]))
        if len(errors) > 80:
            print(f"... {len(errors) - 80} more")
        return 1
    print(
        f"SEO checks passed: {len(pages)} sitemap pages, unique metadata, canonicals, h1, links, reachability"
    )
    return 0


if __name__ == "__main__":
    sys.exit(main(Path(sys.argv[1] if len(sys.argv) > 1 else "dist").resolve()))
