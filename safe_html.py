"""Small formatting allowlist for imported prose, never executable markup."""
from html import escape, unescape
from html.parser import HTMLParser
import functools
import re


class _Prose(HTMLParser):
    tags = {'b', 'strong', 'i', 'em', 'u', 's', 'sub', 'sup', 'br', 'span'}

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.parts = []
        self.hidden = 0

    def handle_starttag(self, tag, attrs):
        if tag in ('script', 'style', 'iframe', 'object'):
            self.hidden += 1
        elif not self.hidden and tag in self.tags:
            safe = []
            for key, value in attrs:
                if key == 'class' and value == 'card-strong':
                    safe.append('class="card-strong"')
                elif key == 'style' and value:
                    styles = []
                    for declaration in value.split(';'):
                        prop, _, val = declaration.partition(':')
                        prop, val = prop.strip().lower(), val.strip()
                        if ((prop == 'color' and re.fullmatch(r'#[0-9a-fA-F]{6}', val))
                            or (prop == 'font-weight' and val in ('bold', 'normal', '900'))
                            or (prop == 'font-size' and val == '1.4em')):
                            styles.append(prop + ':' + val)
                    if styles: safe.append('style="' + ';'.join(styles) + '"')
            self.parts.append('<' + tag + (' ' + ' '.join(safe) if safe else '') + '>')

    def handle_endtag(self, tag):
        if tag in ('script', 'style', 'iframe', 'object'):
            self.hidden = max(0, self.hidden - 1)
        elif not self.hidden and tag in self.tags and tag != 'br':
            self.parts.append('</' + tag + '>')

    def handle_data(self, data):
        if not self.hidden:
            self.parts.append(escape(data))


def sanitize_prose(value):
    parser = _Prose()
    parser.feed(str(value))
    parser.close()
    return ''.join(parser.parts)


# Card markup allowlist. Tags and attributes the engine itself emits pass through
# byte for byte; any other "<" becomes "&lt;", so imported text can never form a
# live tag, event handler or script. Whitespace follows the HTML tokenizer
# (tab, LF, FF, CR, space) so this parser never sees fewer attributes than a browser.
CARD_TAGS = frozenset({
    'div', 'span', 'p', 'strong', 'b', 'i', 'em', 'u', 's', 'sub', 'sup', 'small', 'br', 'hr',
    'h1', 'h2', 'h3', 'h4', 'h5', 'h6', 'table', 'thead', 'tbody', 'tfoot', 'tr', 'th', 'td',
    'ul', 'ol', 'li',
    # The engine's inline artwork (card_engine.INLINE_SVG_TAGS): plain shapes, nothing that loads or runs anything.
    'svg', 'g', 'path', 'circle', 'ellipse', 'rect', 'line', 'polygon', 'polyline'})
CARD_ATTRIBUTES = frozenset({'class', 'style', 'title', 'colspan', 'rowspan', 'data-source-id', 'aria-hidden',
    # card_engine.INLINE_SVG_ATTRIBUTES: geometry and paint only (no href, no event handlers).
    'xmlns', 'viewbox', 'preserveaspectratio', 'width', 'height', 'fill', 'stroke', 'stroke-width',
    'stroke-linecap', 'stroke-linejoin', 'stroke-miterlimit', 'opacity', 'fill-opacity', 'stroke-opacity',
    'fill-rule', 'd', 'cx', 'cy', 'r', 'rx', 'ry', 'x', 'y', 'x1', 'y1', 'x2', 'y2', 'points', 'transform'})
_WS = r'[ \t\n\r\f]'
_ATTRIBUTE = (_WS + r'+([^ \t\n\r\f"\'<>/=]+)(?:' + _WS + r'*=' + _WS
              + r'*("[^"]*"|\'[^\']*\'|[^ \t\n\r\f"\'=<>`]+))?')
_ATTRIBUTE_RE = re.compile(_ATTRIBUTE)
_START_TAG = re.compile(r'<([A-Za-z][A-Za-z0-9]*)((?:' + _ATTRIBUTE + r')*)' + _WS + r'*/?>')
_END_TAG = re.compile(r'</([A-Za-z][A-Za-z0-9]*)' + _WS + r'*>')


_STYLE_URL = re.compile(r'url\(\s*([\'"]?)(.*?)\1\s*\)', re.I | re.S)
_STYLE_STRING = re.compile(r'"[^"]*"|\'[^\']*\'')
_STYLE_BANNED = re.compile(r'javascript:|expression\s*\(|@import|image-set|cross-fade|element\s*\(', re.I)


def _safe_style(css):
    """A style that loads nothing from outside the page. The engine's own artwork is url('data:image/...');
    any other address (a remote image would tell a server the deck was opened), a CSS escape that could
    spell one, or a quoted string holding one, fails."""
    if '\\' in css or _STYLE_BANNED.search(css):
        return False
    for start in re.finditer(r'url\s*\(', css, re.I):
        found = _STYLE_URL.match(css, start.start())
        if not found or not (found.group(2) == '' or found.group(2).lower().startswith('data:image/')):
            return False
    return not any(':' in text or '/' in text for text in _STYLE_STRING.findall(_STYLE_URL.sub('', css)))


def _safe_attribute(name, value):
    name = name.lower()
    if name not in CARD_ATTRIBUTES:
        return False
    if value[:1] in ('"', "'") and value[-1:] == value[:1]:
        value = value[1:-1]
    value = unescape(value)            # the browser decodes character references before reading the value
    if name == 'style':
        return _safe_style(value)
    return not re.search(r'url\s*\(|javascript:', value, re.I)    # SVG paint and geometry never reference anything


@functools.lru_cache(maxsize=1 << 14)
def _allowed_start_tag(text):
    """Whether a start tag (its exact text, as _START_TAG matched it) passes. A deck repeats the
    same few hundred tags thousands of times; each is judged once."""
    tag = _START_TAG.match(text)
    return bool(tag) and tag.end() == len(text) and tag.group(1).lower() in CARD_TAGS and all(
        _safe_attribute(name, value) for name, value in _ATTRIBUTE_RE.findall(tag.group(2)))


# Start tags already matched and allowed, as written. From a "<" not followed by "/", the text up to
# the first ">" is in here only if _START_TAG matches exactly that text there as well: no part of the
# pattern but its last ">" can match a ">" outside quotes, and an allowed tag with a ">" inside quotes
# is never looked up (the text up to its first ">" is not the tag). So a hit skips the pattern, which
# otherwise reads every long drawing (an SVG path) again on every card.
_allowed_texts = set()


def sanitize_card_html(markup):
    out = []
    append = out.append
    position = 0
    while True:
        start = markup.find('<', position)
        if start < 0:
            append(markup[position:])
            return ''.join(out)
        append(markup[position:start])
        if markup.startswith('/', start + 1):
            tag = _END_TAG.match(markup, start)
        else:
            close = markup.find('>', start)
            if close > 0 and markup[start:close + 1] in _allowed_texts:
                append(markup[start:close + 1])
                position = close + 1
                continue
            tag = None
        if not (tag and tag.group(1).lower() in CARD_TAGS):
            tag = _START_TAG.match(markup, start)
            if tag and not _allowed_start_tag(tag.group(0)):
                tag = None
            elif tag and len(_allowed_texts) < 1 << 16:
                _allowed_texts.add(tag.group(0))
        if tag:
            append(tag.group(0))
            position = tag.end()
        else:
            append('&lt;')
            position = start + 1


def sanitize_deck(document):
    """The deck with the markup between <body> and its own fit-to-card <script> neutralized."""
    lowered = document.lower()
    body = lowered.find('<body>')
    script = lowered.rfind('<script>')
    if body < 0:
        return document
    body += len('<body>')
    end = script if script > body else len(document)
    return document[:body] + sanitize_card_html(document[body:end]) + document[end:]


def sanitize_deck_file(path):
    """sanitize_deck on a file, rewritten only if anything changed."""
    with open(path, encoding='utf-8', newline='') as source:
        document = source.read()
    cleaned = sanitize_deck(document)
    if cleaned != document:
        with open(path, 'w', encoding='utf-8', newline='') as output:
            output.write(cleaned)
