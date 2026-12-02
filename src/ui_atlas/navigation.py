"""Check relative links and deep anchors in an exported run."""
from html.parser import HTMLParser
from urllib.parse import unquote, urlsplit


class Links(HTMLParser):
    def __init__(self):
        super().__init__()
        self.ids = set()
        self.links = []

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        if "id" in attrs:
            self.ids.add(attrs["id"])
        attribute = {"a": "href", "link": "href", "img": "src", "script": "src"}.get(tag)
        if attribute in attrs:
            self.links.append(attrs[attribute])


def check_links(root):
    root = root.resolve()
    pages, errors, count = {}, [], 0
    for file in root.rglob("*.html"):
        if any(part.startswith(".") for part in file.relative_to(root).parts):
            continue
        if file.is_symlink():
            errors.append(dict(page=str(file.relative_to(root)), problem="页面是符号链接"))
            continue
        parsed = Links()
        parsed.feed(file.read_text(encoding="utf-8"))
        pages[file] = parsed
    for file, page in pages.items():
        for href in page.links:
            count += 1
            line = dict(page=str(file.relative_to(root)), link=href)
            try:
                if href is None:
                    raise ValueError("missing link attribute")
                url = urlsplit(href)
                target = (file.parent / unquote(url.path)).resolve() if url.path else file
            except (OSError, RuntimeError, ValueError):
                errors.append(line | {"problem": "链接无效"})
                continue
            if url.scheme or url.netloc or not target.is_relative_to(root):
                errors.append(line | {"problem": "链接越出运行目录"})
            elif not target.is_file():
                errors.append(line | {"problem": "目标文件不存在"})
            elif url.fragment and target in pages and unquote(url.fragment) not in pages[target].ids:
                errors.append(line | {"problem": "页内定位不存在"})
    return dict(pages=len(pages), links=count, errors=errors)
