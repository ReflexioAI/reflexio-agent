"""Render chat replies, passive HTML fragments, and tool source."""

import json
import re
from functools import lru_cache
from html import escape, unescape
from html.parser import HTMLParser

import nh3
from markdown_it import MarkdownIt
from markdown_it.renderer import RendererHTML
from pygments import highlight
from pygments.formatters.html import HtmlFormatter
from pygments.lexer import inherit
from pygments.lexers import get_lexer_by_name
from pygments.lexers.shell import BashLexer
from pygments.token import String

from reflexio_agent.core.capabilities import SPEECH_LINE_LIMIT

# Use source-language lexers only. Some Pygments aliases decode token dumps or archives.
_languages = frozenset(
    "html htm xml svg css scss js javascript jsx ts typescript tsx json python py "
    "bash sh shell zsh powershell yaml yml toml ini md markdown sql rs rust go "
    "c cpp c++ csharp cs java kotlin swift ruby rb php diff dockerfile".split()
)
_code_limit = 32_000
_json_tokens = re.compile(r'"(?:[^"\\]|\\.)*"|[\[\]{}:,]|[^\[\]{}:," \t\r\n]+')
_tags = set(
    "section div span p strong b em i small mark h1 h2 h3 h4 ul ol li dl dt dd table "
    "caption thead tbody tr th td figure figcaption progress meter details summary br hr".split()
)
# All accepted properties draw or lay out local content.
_styles = set(
    "color background-color accent-color font-size font-weight text-align border-radius display "
    "flex-wrap flex-direction flex flex-grow flex-shrink flex-basis gap padding align-items "
    "justify-content grid-template-columns width min-width max-width height min-height max-height "
    "box-sizing line-height border border-color border-width border-style border-top border-bottom "
    "margin margin-top margin-bottom margin-left margin-right padding-top padding-bottom "
    "padding-left padding-right".split()
)


def _attribute(tag, name, value):
    if name != "style":
        return value
    if len(value) > 2048:
        return None
    declarations = []
    for declaration in value.split(";"):
        key, _, raw = declaration.partition(":")
        key, raw = key.strip().lower(), raw.strip()
        # A solid background shorthand can be expressed as a color-only property.
        if key == "background":
            key = "background-color"
        if key not in _styles:
            continue
        literal = re.fullmatch(r"[a-zA-Z0-9#.% ,\s-]+", raw)
        color = key in {
            "color",
            "background-color",
            "border-color",
            "accent-color",
        } and re.fullmatch(r"(?:rgba?|hsla?)\([0-9.% ,/+-]+\)", raw, re.I)
        # Limit repeat counts and track syntax while supporting common responsive grids.
        grid = key == "grid-template-columns" and re.fullmatch(
            r"repeat\(\s*(?:[1-9]|1[0-2])\s*,\s*(?:[1-9]fr|minmax\(\s*0\s*,\s*1fr\s*\))\s*\)",
            raw,
            re.I,
        )
        if literal or color or grid:
            declarations.append(f"{key}:{raw}")
    return ";".join(declarations) or None


_cleaner = nh3.Cleaner(
    tags=_tags,
    attributes={
        "*": {"style", "aria-label"},
        "meter": {"min", "max", "value"},
        "progress": {"max", "value"},
    },
    tag_attribute_values={"div": {"role": {"img"}}, "span": {"aria-hidden": {"true"}}},
    attribute_filter=_attribute,
    filter_style_properties=_styles,
)


def _fragment(token):
    return _cleaner.clean(token.content.encode("utf-8", "replace").decode())


class _ShellLexer(BashLexer):
    # Match both complete and unfinished ANSI-C quotes without backtracking.
    # Other Bash rules still determine whether a quote starts at this position.
    tokens = {"data": [(r"\$'(?:\\[\s\S]|[^'\\])*+(?:'|\\?\Z)", String.Single), inherit]}


def _highlight_code(source: str, language: str) -> tuple[str, str]:
    label = language or "Code"
    if language in _languages and len(source) <= _code_limit:
        try:
            alias = {"htm": "html", "svg": "xml", "yml": "yaml"}.get(language, language)
            if alias in {"bash", "sh", "shell", "zsh"}:
                lexer = _ShellLexer(stripnl=False, ensurenl=False)
            else:
                lexer = get_lexer_by_name(alias, stripnl=False, ensurenl=False)
            label = lexer.name
            styled = highlight(source, lexer, HtmlFormatter(nowrap=True))
            if not source.endswith("\n"):
                styled = styled.removesuffix("\n")
            # Keep the visible and copied source exact if a lexer normalizes whitespace.
            if unescape(re.sub(r"<[^>]+>", "", styled)) == source:
                return label, styled
        except RecursionError:
            pass
    return label, escape(source)


def _indent_json(source: str) -> str:
    try:
        json.loads(source, parse_int=str, parse_float=str)
    except (ValueError, RecursionError):
        return source

    # Keep the original tokens, including duplicate keys and exact number literals.
    parts = []
    previous = ""
    depth = length = 0
    for match in _json_tokens.finditer(source):
        token = match[0]
        closing = token in {"]", "}"}
        after_open = previous in {"[", "{"}
        if closing:
            depth -= 1
        if not (after_open and closing) and (after_open or closing or previous == ","):
            token_text = "\n" + "  " * depth + token
        elif previous == ":":
            token_text = " " + token
        else:
            token_text = token
        length += len(token_text)
        if length > _code_limit:
            return source
        parts.append(token_text)
        if token in {"[", "{"}:
            depth += 1
        previous = token
    return "".join(parts)


def render_tool_source(source: str, *, generated: bool) -> str:
    if generated and len(source) <= _code_limit:
        source = _indent_json(source)
    code = _highlight_code(source, "json" if generated else "bash")[1]
    # HTML parsing normalizes literal carriage returns, even inside <pre>.
    return code.replace("\r", "&#13;")


class ReplyRenderer(RendererHTML):
    def link_open(self, tokens, idx, options, env):
        env["in_link"] = True
        return self.renderToken(tokens, idx, options, env)

    def link_close(self, tokens, idx, options, env):
        env["in_link"] = False
        return self.renderToken(tokens, idx, options, env)

    def image(self, tokens, idx, options, env):
        # The same HTML serves notes and partial replies. Never let Markdown
        # initiate a fetch. A completed chat can enhance eligible links.
        token = tokens[idx]
        url = escape(str(token.attrs["src"]))
        label = escape(self.renderInlineAsText(token.children, options, env).strip()) or url
        if env.get("in_link"):
            return f'<span data-photo="{url}">{label}</span>'
        return f'<a data-photo="{url}" href="{url}">{label}</a>'

    def fence(self, tokens, idx, options, env):
        token = tokens[idx]
        language = next(iter(token.info.split()), "").lower()
        spoken = re.fullmatch(r"speech ([a-zA-Z]{2,3}(?:-[a-zA-Z0-9]{2,8})*)", token.info.strip())
        source = token.content
        # Markdown also accepts fences that run to the end of the reply.
        lines = source.count("\n") + int(not source.endswith("\n"))
        closed = token.map and token.map[1] - token.map[0] == lines + 2
        phrase = source.strip()
        if spoken and not closed:
            # A trailing delimiter belongs to the playback markup. Preserve
            # literal delimiters inside properly closed fences.
            phrase = phrase.removesuffix(token.markup).rstrip()
        if spoken and 0 < len(phrase) <= SPEECH_LINE_LIMIT and "\n" not in phrase:
            return f'<span class="spoken-phrase" lang="{spoken[1]}">{escape(phrase)}</span>\n'
        document = language in {"html", "htm", "rich-html"} and re.match(
            r"\s*(?:<!doctype\s+html\b|<html(?:\s|>))", token.content, re.I
        )
        # Isolate drawings and stylesheets so the fragment cleaner need not
        # allow SVG or styles in the chat page itself.
        drawing = language in {"html", "htm", "rich-html", "svg"} and re.search(
            r"<(?:svg|style)\b", token.content, re.I
        )
        if token.info.strip() == "rich-html" and not (document or drawing):
            return '<div class="rich-reply">' + _fragment(token) + "</div>\n"
        if document or (drawing and language != "svg"):
            language = "html"
        label, code = _highlight_code(source, language)
        preview = ""
        if document or drawing:
            # Never run an incomplete document or script.
            closed = closed or source.rstrip().lower().endswith("</html>")
            interactive = (
                closed and document and re.search(r"<script\b|\son[\w-]+\s*=", source, re.I)
            )
            kind = "interactive" if interactive else "static"
            preview = f'<template class="rendered-code document-preview {kind}"></template>'
        elif language in {"html", "htm"}:
            preview = '<template class="rendered-code">' + _fragment(token) + "</template>"
        elif language in {"md", "markdown"}:
            preview = (
                '<template class="rendered-code">'
                + _preview_markdown.render(source)
                + "</template>"
            )
        extension = {
            "markdown": "md",
            "javascript": "js",
            "typescript": "ts",
            "python": "py",
            "rust": "rs",
            "html": "html",
            "bash": "sh",
            "powershell": "ps1",
            "kotlin": "kt",
            "c++": "cpp",
            "csharp": "cs",
            "ruby": "rb",
        }.get(language, language if language in _languages else "txt")
        return (
            f'<div class="code-card" data-language="{escape(label)}" data-extension="{extension}">'
            f"<pre><code>{code}</code></pre>{preview}</div>\n"
        )


class ChatMarkdown(MarkdownIt):
    def validateLink(self, url: str) -> bool:
        return url.lower().startswith(("https://", "http://"))


_preview_markdown = ChatMarkdown("commonmark", {"html": False}).disable("image")
_markdown = ChatMarkdown("commonmark", {"html": False}, renderer_cls=ReplyRenderer)
_markdown.enable(["table", "strikethrough"])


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
