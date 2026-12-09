"""Render ordinary Markdown plus opt-in, passive HTML fragments in assistant replies."""

import re
from functools import lru_cache
from html.parser import HTMLParser

import nh3
from markdown_it import MarkdownIt
from markdown_it.renderer import RendererHTML

_tags = set(
    "section div span p strong b em i small mark h1 h2 h3 h4 ul ol li dl dt dd table "
    "caption thead tbody tr th td figure figcaption progress meter details summary br hr".split()
)
# Only local styling. Exclude URL-bearing declarations, selectors and functions.
_styles = set(
    "color background-color accent-color font-size font-weight text-align border-radius display "
    "flex-wrap flex-direction gap padding align-items justify-content grid-template-columns".split()
)


def _attribute(tag, name, value):
    if name == "style" and not re.fullmatch(r"[a-zA-Z0-9#.%:; ,\s-]{1,512}", value):
        return None
    return value


_cleaner = nh3.Cleaner(
    tags=_tags,
    attributes={
        "*": {"style"},
        "meter": {"min", "max", "value"},
        "progress": {"max", "value"},
    },
    attribute_filter=_attribute,
    filter_style_properties=_styles,
)


def _fragment(token):
    return _cleaner.clean(token.content.encode("utf-8", "replace").decode())


class ReplyRenderer(RendererHTML):
    def fence(self, tokens, idx, options, env):
        token = tokens[idx]
        if token.info.strip() == "rich-html":
            return '<div class="rich-reply">' + _fragment(token) + "</div>\n"
        return super().fence(tokens, idx, options, env)


class ChatMarkdown(MarkdownIt):
    def validateLink(self, url: str) -> bool:
        return url.lower().startswith(("https://", "http://"))


_markdown = ChatMarkdown("commonmark", {"html": False}, renderer_cls=ReplyRenderer)
_markdown.enable(["table", "strikethrough"]).disable("image")


@lru_cache(maxsize=64)
def render_reply(source: str) -> str:
    return _markdown.render(source)


class _TextView(HTMLParser):
    def __init__(self):
        super().__init__()
        self.parts = []

    def handle_data(self, data):
        self.parts.append(data)

    def handle_starttag(self, tag, attrs):
        if tag in ("br", "hr"):
            self.parts.append("\n")

    def handle_endtag(self, tag):
        if tag in ("td", "th"):
            self.parts.append("  ")
        elif tag not in ("span", "strong", "b", "em", "i", "small", "mark", "meter", "progress"):
            self.parts.append("\n")


def terminal_reply(source: str) -> str:
    if "rich-html" not in source:
        return source
    lines = source.split("\n")
    for token in reversed(_markdown.parse(source)):
        if token.type == "fence" and token.info.strip() == "rich-html" and token.map:
            view = _TextView()
            view.feed(_fragment(token))
            start, end = token.map
            lines[start:end] = ["".join(view.parts).strip()]
    return "\n".join(lines)
