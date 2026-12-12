"""HTML and text sanitization helpers to prevent XSS."""

from __future__ import annotations

import html
import re
from html.parser import HTMLParser

ALLOWED_TAGS = {
    "p",
    "br",
    "ul",
    "ol",
    "li",
    "strong",
    "b",
    "em",
    "i",
    "u",
    "h1",
    "h2",
    "h3",
    "h4",
    "blockquote",
    "code",
    "pre",
    "hr",
    "span",
    "div",
}
VOID_TAGS = {"br", "hr"}
STRIP_CONTENT_TAGS = {"script", "style", "iframe", "object", "embed", "svg"}


class _SafeHTMLSanitizer(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.parts: list[str] = []
        self._skip_depth = 0

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        tag_l = tag.lower()
        if tag_l in STRIP_CONTENT_TAGS:
            self._skip_depth += 1
            return
        if self._skip_depth > 0:
            return
        if tag_l in ALLOWED_TAGS:
            self.parts.append(f"<{tag_l}>")

    def handle_startendtag(
        self, tag: str, attrs: list[tuple[str, str | None]]
    ) -> None:
        tag_l = tag.lower()
        if self._skip_depth > 0 or tag_l in STRIP_CONTENT_TAGS:
            return
        if tag_l in VOID_TAGS:
            self.parts.append(f"<{tag_l}>")

    def handle_endtag(self, tag: str) -> None:
        tag_l = tag.lower()
        if tag_l in STRIP_CONTENT_TAGS:
            if self._skip_depth > 0:
                self._skip_depth -= 1
            return
        if self._skip_depth > 0:
            return
        if tag_l in ALLOWED_TAGS and tag_l not in VOID_TAGS:
            self.parts.append(f"</{tag_l}>")

    def handle_data(self, data: str) -> None:
        if self._skip_depth > 0:
            return
        self.parts.append(html.escape(data, quote=False))


def sanitize_html(raw_html: str) -> str:
    """Allow safe structural tags while stripping scripts, event handlers, and unsafe elements."""
    if not raw_html:
        return ""
    parser = _SafeHTMLSanitizer()
    parser.feed(str(raw_html))
    parser.close()
    return "".join(parser.parts).strip()


def html_to_plain_text(raw_html: str) -> str:
    """Convert sanitized or raw HTML into clean plain text."""
    if not raw_html:
        return ""
    cleaned = sanitize_html(raw_html)
    text = re.sub(r"</?(p|div|li|h[1-4]|br|blockquote)[^>]*>", "\n", cleaned)
    text = re.sub(r"<[^>]+>", "", text)
    text = html.unescape(text)
    lines = [line.strip() for line in text.splitlines()]
    return "\n".join(line for line in lines if line)


def clean_text(value: str | None, max_length: int = 5000) -> str:
    """Trim and normalize plain text inputs."""
    if value is None:
        return ""
    return str(value).strip()[:max_length]
