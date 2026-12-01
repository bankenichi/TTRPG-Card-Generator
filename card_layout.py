"""Card layout planner.

Decides, before any browser sees the deck, which orientation an item uses, how
many cards it needs and where each card ends. It works from the bundled fonts'
real character widths and the card stylesheet's own numbers, so its estimate of
how tall a block of rules text renders is close to what a browser produces.

The browser still has the last word: the fit script in the deck measures the
real layout, balances the two columns natively and picks the final font. The
planner's job is to hand it cards that fit at a readable size and are evenly
filled. Everything here is deterministic and identical on every platform.

Rules it keeps:
* body text is planned no smaller than READABLE_FONT; an item that does not
  fit at that size gets more cards, each filled about equally;
* a table is one unit and is never broken by the browser. Only a table too
  tall for a whole column is divided, after first tightening its rows, and
  every part repeats the column headers;
* a heading stays with the text it introduces;
* a card ends between two blocks where it can, otherwise at a sentence end.
"""
import html as html_lib
import math
import re
from functools import lru_cache

import font_metrics
from parser_utils import clean_tags

# --- Sizes shared with the fit script in card_engine.py -------------------
# Largest body text. A card with little text stops growing here and leaves
# the rest of the card empty, rather than filling it with oversized type.
MAX_FONT = 10.0
# The fit script scales line spacing, title, icon and divider between these
# two body sizes. They anchor those ratios and are not limits themselves.
SCALE_SMALLEST, SCALE_LARGEST = 4.5, 11.5
# Smallest body text the planner will ask for: 7 CSS px prints at 5.25 pt
# (x-height about 1 mm). Items that cannot fit at this size are split over
# more cards. Table cells are set at 90% of the body size.
READABLE_FONT = 7.0
# Smallest size of the styled small print: source line, type line and footer.
SMALL_PRINT = 6.3
# The fit script may go below the readable size rather than clip text when a
# card the planner could not predict still does not fit. Never planned for.
EMERGENCY_FONT = 4.5
FONT_STEP = 0.25
# Share of the content height the planner leaves unused, to absorb the gap
# between its estimate and a real browser's layout. 2% was chosen by the user
# on 2026-11-29 after measuring it in export Chromium and the Android WebView.
SAFETY = 0.02

_UNITS = font_metrics.UNITS_PER_EM
_FACES = (font_metrics.REGULAR, font_metrics.BOLD, font_metrics.ITALIC)
_SPACE = font_metrics.REGULAR[' ']
_FALLBACK = 1200
_LINE_NORMAL = 1.362  # Open Sans 'line-height: normal'

CARD_WIDTH = {'portrait': 240, 'landscape': 336}
CARD_HEIGHT = {'portrait': 336, 'landscape': 240}
PADDING = {'portrait': (16, 16), 'landscape': (6, 16)}  # vertical, horizontal
BORDER = 3
COLUMN_GAP = 20


def font_sizes(smallest=READABLE_FONT):
    count = int(round((MAX_FONT - smallest) / FONT_STEP))
    return [MAX_FONT - FONT_STEP * i for i in range(count + 1)]


def shrink_ratio(size):
    return (size - SCALE_SMALLEST) / (SCALE_LARGEST - SCALE_SMALLEST)


@lru_cache(maxsize=None)
def line_height(size):
    """Body line height in px, as the fit script sets it (kept per size: asked for every block at every size)."""
    return round(1.1 + shrink_ratio(size) * 0.25, 2) * size


def content_width(layout):
    return CARD_WIDTH[layout] - 2 * BORDER - 2 * PADDING[layout][1]


def column_width(layout, columns):
    return (content_width(layout) - COLUMN_GAP * (columns - 1)) / columns


# --- Text measurement -------------------------------------------------------
_TAG = re.compile(r'<(/?)([a-zA-Z][a-zA-Z0-9]*)[^>]*>')
_SOFT_BREAK = re.compile(r'(?<=[A-Za-z]-)(?=[A-Za-z])|(?<=[/—–])(?=[^\s\d])')
_BOLD_TAGS = {'b', 'strong', 'th'}
_ITALIC_TAGS = {'i', 'em'}

# Browsers disagree about text width. Android, macOS and high-density Windows
# displays place glyphs at their exact scaled width ("linear"). Chromium on a
# standard-density Windows display, which includes the PDF exporter, rounds
# the font to a whole pixel size and every glyph to a whole pixel ("hinted"),
# so 6.5px text is exactly as wide as 7px text. The planner must produce cards
# that fit in both, so by default it takes the wider of the two for each word.
WIDTH_MODEL = 'widest'  # 'widest', 'linear' or 'hinted'
_hinted_words = {}
# Font units of every piece of text measured so far, one table per face: the same words recur all through a library.
_piece_units = ({}, {}, {})
# word_widths of short markup at a size, kept: table cells and card frames repeat the same text on item after item.
# (A paragraph keeps its own widths while it is planned: kept for good, a library's would fill a phone's memory.)
_width_memo = {}
SHORT_MARKUP = 120
# TextBlock line counts by (parts, bold, size, width left): paragraphs recur too.
_lines_memo = {}


def clear_caches():
    """Forget what was measured (the engine calls this after each category: a phone has little memory to spare)."""
    _width_memo.clear(); _lines_memo.clear(); _hinted_words.clear()
    for table in _piece_units:
        table.clear()
    _measured_words.cache_clear()


def measure_words(markup, bold=False, upper=False):
    """Split inline markup into breakable words.

    Returns [(glue, face, text, units), ...]: `glue` says a space precedes the
    word when it stays on the same line (a line may also break where there is
    none, after a hyphen or slash), `face` indexes regular/bold/italic, and
    `units` is the word's exact width in font units. The planner measures the
    same text again for every layout and size it tries, so results are kept;
    each caller gets a list of its own.
    """
    return list(_measured_words(markup, bool(bold), bool(upper)))


@lru_cache(maxsize=1 << 15)
def _measured_words(markup, bold, upper):
    words = []
    state = {'bold': 1 if bold else 0, 'italic': 0, 'space': False}

    def add(text):
        text = html_lib.unescape(text)
        if upper:
            text = text.upper()
        for part in re.split(r'(\s+)', text):
            if not part:
                continue
            if part.isspace():
                state['space'] = True
                continue
            face = 1 if state['bold'] else 2 if state['italic'] else 0
            known = _piece_units[face]
            for index, piece in enumerate(_SOFT_BREAK.split(part)):
                units = known.get(piece)
                if units is None:
                    table = _FACES[face]
                    units = known[piece] = sum(table.get(char, _FALLBACK) for char in piece)
                if index == 0 and words and not state['space'] and words[-1][1] == face:
                    glue, _, previous, width = words[-1]
                    words[-1] = (glue, face, previous + piece, width + units)
                elif index == 0 and words and not state['space']:
                    # Same word in a different face: keep it on the same line.
                    words.append((None, face, piece, units))
                else:
                    words.append((index == 0 and bool(words), face, piece, units))
            state['space'] = False

    position = 0
    for match in _TAG.finditer(markup):
        add(markup[position:match.start()])
        position = match.end()
        name, step = match.group(2).lower(), -1 if match.group(1) else 1
        if name in _BOLD_TAGS:
            state['bold'] = max(0, state['bold'] + step)
        elif name in _ITALIC_TAGS:
            state['italic'] = max(0, state['italic'] + step)
        elif name in ('br', 'p', 'div', 'li'):
            state['space'] = True
    add(markup[position:])
    return tuple(words)


def _hinted(face, text, pixels):
    cache = _hinted_words.setdefault((face, pixels), {})
    width = cache.get(text)
    if width is None:
        table = _FACES[face]
        width = cache[text] = sum(int(table.get(char, _FALLBACK) * pixels / _UNITS + 0.5) for char in text)
    return width


def word_widths(words, size):
    """[(space before, width), ...] in px at `size`; joined pieces are merged."""
    pixels = int(size + 0.5)
    scale = size / _UNITS
    linear, hinted = WIDTH_MODEL != 'hinted', WIDTH_MODEL != 'linear'
    space = max(_SPACE * scale if linear else 0, int(_SPACE * pixels / _UNITS + 0.5) if hinted else 0)
    # The hinted widths of this pixel size, one cache per face, looked up once per call:
    # this runs for every word of every block at every size the planner tries.
    if hinted:
        caches = [_hinted_words.setdefault((face, pixels), {}) for face in range(len(_FACES))]
        hints = [caches[face].get(text) for _, face, text, _ in words]
        if None in hints:
            hints = [_hinted(face, text, pixels) if hint is None else hint for (_, face, text, _), hint in zip(words, hints)]
        if linear:
            widths = [max(units * scale, hint) for (_, _, _, units), hint in zip(words, hints)]
        else:
            widths = [max(0, hint) for hint in hints]
    else:
        widths = [max(units * scale, 0) for _, _, _, units in words]
    result = []
    append = result.append
    for (glue, _, _, _), width in zip(words, widths):
        if glue is None and result:
            result[-1] = (result[-1][0], result[-1][1] + width)
        else:
            append((space if glue else 0.0, width))
    return result


def markup_widths(markup, size, bold=False, upper=False):
    """word_widths(measure_words(markup, bold, upper), size) as a tuple; short markup is kept for the next time."""
    if len(markup) > SHORT_MARKUP:
        return tuple(word_widths(_measured_words(markup, bool(bold), bool(upper)), size))
    key = (markup, size, bool(bold), bool(upper), WIDTH_MODEL)
    widths = _width_memo.get(key)
    if widths is None:
        if len(_width_memo) >= 1 << 16:
            _width_memo.clear()
        widths = _width_memo[key] = tuple(word_widths(_measured_words(markup, bool(bold), bool(upper)), size))
    return widths


def markup_width(markup, size, bold=False, upper=False):
    """text_width(measure_words(markup, bold, upper), size)."""
    widths = markup_widths(markup, size, bold, upper)
    return sum(glue + width for glue, width in widths) - (widths[0][0] if widths else 0)


def count_lines(widths, limit):
    """Lines the words take in `limit` px, breaking over-long words anywhere."""
    if not widths:
        return 0
    lines, used = 1, 0.0
    for glue, width in widths:
        if used and used + glue + width <= limit:
            used += glue + width
            continue
        if used:
            lines += 1
        if width > limit > 0:
            extra = math.ceil(width / limit) - 1
            lines += extra
            used = width - extra * limit
        else:
            used = width
    return lines


def line_ends(widths, limit):
    """Index one past the last word of every line."""
    ends, used = [], 0.0
    for index, (glue, width) in enumerate(widths):
        if used and used + glue + width <= limit:
            used += glue + width
            continue
        if used:
            ends.append(index)
        used = width - (math.ceil(width / limit) - 1) * limit if width > limit > 0 else width
    if widths:
        ends.append(len(widths))
    return ends


def text_width(words, size):
    widths = word_widths(words, size)
    return sum(glue + width for glue, width in widths) - (widths[0][0] if widths else 0)


# --- Blocks -----------------------------------------------------------------
# A block is one flattened entry. It renders as "pieces" that never break
# across columns or cards: (height in px, break level before it, part number).
# A browser may break columns at COLUMN_BREAK; the planner only ends a card
# at CARD_BREAK.
NO_BREAK, COLUMN_BREAK, CARD_BREAK = 0, 1, 2
_BLOCK_END = re.compile(r'</(?:p|div|li|ul|table|tr)>|<br\s*/?>', re.I)
_BULLET = [(False, 0, '•', font_metrics.REGULAR['•'])]
_CELL_PADDING = 8.0  # 4px each side; ruled tables add one shared 1px border
_TABLE_FONT = 0.9


def _cells(row):
    return row if isinstance(row, list) else row.get('row', []) if isinstance(row, dict) else [row]


class TextBlock:
    """A paragraph, heading or bullet: wrapped lines plus margins (in em)."""
    kind = 'text'

    def __init__(self, entry, markup, bold=False, indent=0.0, bullet=False, top=0.0, bottom=0.4,
                 heading=False, splittable=False, segments=False):
        self.entry = entry
        parts = _BLOCK_END.split(markup) if segments else [markup]
        # The parts that hold words (segments), their words measured once; their widths are kept per size
        # while this block lives (markup_widths keeps a short part's for every block).
        measured = [(part, _measured_words(part, bool(bold), False)) for part in parts]
        measured = [(part, words) for part, words in measured if words]
        self.parts = tuple(part for part, _ in measured)
        self._words = [words for _, words in measured]
        self.bold = bool(bold)
        self.segments = len(self.parts)
        self.empty = not self.parts
        self.indent, self.bullet, self.top, self.bottom = indent, bullet, top, bottom
        self.heading, self.splittable = heading, splittable
        self._pieces, self._widths = {}, {}

    def widths(self, size):
        widths = self._widths.get(size)
        if widths is None:
            widths = self._widths[size] = [markup_widths(part, size, self.bold) if len(part) <= SHORT_MARKUP
                                           else word_widths(words, size) for part, words in zip(self.parts, self._words)]
        return widths

    def lead(self, size):
        return self.top * size

    def text_limit(self, width, size):
        """Width left for the text in px."""
        room = width - self.indent * size
        if self.bullet:
            room -= text_width(_BULLET, size) + 0.4 * size
        return max(room, size)

    def lines(self, width, size):
        limit = self.text_limit(width, size)
        # The same paragraph recurs all through a library (reprints, shared traits), at the same sizes and widths.
        key = (self.parts, self.bold, size, limit, WIDTH_MODEL)
        count = _lines_memo.get(key)
        if count is None:
            if len(_lines_memo) >= 1 << 17:
                _lines_memo.clear()
            count = _lines_memo[key] = max(sum(count_lines(segment, limit) for segment in self.widths(size)), 1)
        return count

    def pieces(self, width, size):
        key = (width, size)
        pieces = self._pieces.get(key)
        if pieces is None:
            count, line = self.lines(width, size), line_height(size)
            level = CARD_BREAK if self.splittable else COLUMN_BREAK
            # A column or card never keeps fewer than two lines of a paragraph.
            if self.segments > 1:
                # Nested paragraphs each add their own bottom margin.
                pieces = [(count * line + 0.4 * size * (self.segments - 1), CARD_BREAK, 0)]
            elif count < 4:
                pieces = [(count * line, CARD_BREAK, 0)]
            else:
                pieces = ([(2 * line, CARD_BREAK, 0)] + [(line, level, n) for n in range(2, count - 2)]
                          + [(2 * line, level, count - 2)])
            self._pieces[key] = pieces
        return pieces, True


class TableBlock:
    """A rules table: optional caption, header row and body rows."""
    kind = 'table'
    empty, top, bottom, heading, splittable = False, 0.0, 0.4, False, True

    def __init__(self, entry):
        from card_engine import get_cell_text
        self.entry = entry
        name = clean_tags(entry.get('name') or entry.get('caption') or '').strip()
        self.caption = name if name and _measured_words(name, True, False) else None
        styles = [str(style or '').split() for style in entry.get('colStyles', [])]
        labels = entry.get('colLabels', [])
        self.header = [self._cell(clean_tags(str(label)), True) for label in labels] if labels else None
        self.rows = [[self._cell(get_cell_text(cell), False) for cell in _cells(row)]
                     for row in entry.get('rows', [])]
        self.columns = max([len(labels)] + [len(row) for row in self.rows] + [0])
        self.share = [0.16666 if index < len(styles) and 'col-2' in styles[index] else None
                      for index in range(self.columns)]
        self.rigid = [index < len(styles) and 'auto-w' in styles[index] for index in range(self.columns)]
        # Cells styled border-0 (monster ability tables) draw no rules.
        self.rule = 0.0 if self.columns and all(index < len(styles) and 'border-0' in styles[index]
                                                for index in range(self.columns)) else 1.0
        # Rows of a compact table carry 1px instead of 2px above and below.
        self.compact = bool(entry.get('_compact'))
        self._pieces, self._cell_widths, self._lead = {}, {}, {}

    @staticmethod
    def _cell(text, bold):
        return (text, bold), len(text) < 10

    def lead(self, size):
        return 6.0 if self.caption else 0.0

    def _measured(self, size):
        """Every row's cells as word widths at the table's font size."""
        rows = self._cell_widths.get(size)
        if rows is None:
            cell_size = _TABLE_FONT * size
            rows = self._cell_widths[size] = [
                [(markup_widths(text, cell_size, bold), nowrap) for (text, bold), nowrap in row]
                for row in ([self.header] if self.header else []) + self.rows]
        return rows

    def _column_widths(self, rows, width):
        """Browser automatic table layout in px, and whether the table fits."""
        edge = _CELL_PADDING + self.rule
        low, high = [edge] * self.columns, [edge] * self.columns
        for row in rows:
            for index, (widths, nowrap) in enumerate(row):
                full = sum(glue + word for glue, word in widths) - (widths[0][0] if widths else 0) + edge
                if nowrap or self.rigid[index]:
                    least = full
                else:
                    # A wrapping cell can narrow to its longest word.
                    least = max((word for _, word in widths), default=0.0) + edge
                if least > low[index]:
                    low[index] = least
                if full > high[index]:
                    high[index] = full
        if not self.columns:
            return [], True
        if sum(low) > width + 1.5:
            return low, False
        widths = [max(share * width, low[index]) if share else None for index, share in enumerate(self.share)]
        free = [index for index, value in enumerate(widths) if value is None]
        rest = width - sum(value for value in widths if value)
        if free:
            least, most = sum(low[i] for i in free), sum(high[i] for i in free)
            if rest >= most:
                for i in free:
                    widths[i] = high[i] + (rest - most) * (high[i] / most if most else 1 / len(free))
            elif rest > least:
                spread = (rest - least) / (most - least)
                for i in free:
                    widths[i] = low[i] + (high[i] - low[i]) * spread
            else:
                for i in free:
                    widths[i] = low[i]
        return widths, True

    def pieces(self, width, size):
        key = (width, size)
        cached = self._pieces.get(key)
        if cached is None:
            rows = self._measured(size)
            columns, fits = self._column_widths(rows, width)
            line, inset = _TABLE_FONT * line_height(size), _CELL_PADDING + self.rule
            heights = []
            for row in rows:
                lines = 1
                for index, (widths, nowrap) in enumerate(row):
                    if not nowrap and index < len(columns):
                        lines = max(lines, count_lines(widths, max(columns[index] - inset, 1)))
                heights.append(lines * line + (2.0 if self.compact else 4.0) + self.rule)
            first = self.rule
            if self.caption:
                first += max(count_lines(markup_widths(self.caption, size, True), width), 1) * line_height(size) + 0.4 * size
            if self.header:
                first += heights.pop(0)
            heights = heights or [0.0]
            # A table never breaks: a continuation would have no header row.
            pieces = [(first + heights[0], CARD_BREAK, 0)] + [
                (height, NO_BREAK, number) for number, height in enumerate(heights) if number]
            self._lead[key] = first
            cached = self._pieces[key] = (pieces, fits)
        return cached

    def tighten(self, width, size, limit):
        """Make the table compact if it is taller than `limit`. Returns whether it changed."""
        pieces, _ = self.pieces(width, size)
        if self.compact or sum(height for height, _, _ in pieces) <= limit:
            return False
        self.compact = True
        self.entry = dict(self.entry, _compact=True)
        self._pieces.clear()
        return True

    def divided(self, width, size, limit):
        """This table as the fewest evenly filled tables no taller than `limit`.

        Used only when the table cannot fit one column at the readable size.
        Every part repeats the column headers; the caption stays on the first.
        """
        pieces, _ = self.pieces(width, size)
        rows = self.entry.get('rows', [])
        if len(pieces) < 2 or len(pieces) != len(rows):
            return [self]
        heights = [height for height, _, _ in pieces]
        overhead = self._lead[(width, size)]  # caption and header, repeated on every part

        def cut(cap):
            groups, used = [[0]], heights[0]
            for number in range(1, len(heights)):
                extra = heights[number]
                if used + extra > cap:
                    groups.append([number])
                    used = extra + overhead
                else:
                    groups[-1].append(number)
                    used += extra
            return groups

        groups = cut(limit)
        if len(groups) < 2:
            return [self]
        low, high = sum(heights) / len(groups), limit
        for _ in range(12):
            middle = (low + high) / 2
            trial = cut(middle)
            if len(trial) <= len(groups):
                groups, high = trial, middle
            else:
                low = middle
        parts = []
        for group in groups:
            part = dict(self.entry, rows=[rows[number] for number in group])
            if parts:
                # Later parts repeat the column headers, not the caption.
                part.pop('name', None)
                part.pop('caption', None)
            parts.append(TableBlock(part))
        return parts


def _run_in_heading(entry):
    return '<strong>' + clean_tags(entry.get('name', '')) + ':</strong>'


def make_block(entry):
    """Describe one flattened entry exactly as parse_entry_to_html renders it."""
    from card_engine import parse_entry_to_html
    if isinstance(entry, str):
        return TextBlock(entry, clean_tags(entry), splittable=True)
    if isinstance(entry, dict):
        kind = entry.get('type')
        depth = entry.get('depth', 0)
        if kind == 'nested_header':
            return TextBlock(entry, clean_tags(entry.get('name', '')) + ':', bold=True, heading=True)
        if kind == 'run_in':
            return TextBlock(entry, _run_in_heading(entry) + ' ' + clean_tags(entry.get('entry', '')), splittable=True)
        if kind == 'bulleted_string':
            return TextBlock(entry, clean_tags(entry.get('entry', '')), indent=depth * 1.2, bullet=True, splittable=True)
        if kind == 'bulleted_header':
            name = clean_tags(entry.get('name', '')).strip()
            while name.endswith(':'):
                name = name[:-1].strip()
            return TextBlock(entry, name + ':', bold=True, indent=depth * 1.2, bullet=True, top=0.4, bottom=0.2, heading=True)
        if kind == 'indented_string':
            return TextBlock(entry, clean_tags(entry.get('entry', '')), indent=0.8 + depth * 1.2, splittable=True)
        if kind == 'table':
            return TableBlock(entry)
    markup = parse_entry_to_html(entry)
    # Nested lists are indented by the browser; allow for it.
    return TextBlock(entry, markup, indent=1.2 if '<li' in markup else 0.0, segments=True)


class Content:
    """An item's blocks, with their measured pieces cached per column width and size."""

    def __init__(self, blocks):
        self.blocks = blocks
        self._atoms = {}

    def atoms(self, width, size):
        """([(height, gap before, break level, block index, part), ...], every table fits the width)."""
        key = (width, size)
        cached = self._atoms.get(key)
        if cached is None:
            atoms, fits, previous = [], True, None
            for index, block in enumerate(self.blocks):
                if block.empty:
                    continue
                pieces, block_fits = block.pieces(width, size)
                fits = fits and block_fits
                height, level, part = pieces[0]
                if previous is None:
                    gap = 0.0
                else:
                    # Adjacent vertical margins collapse to the larger one.
                    gap = max(block.lead(size), previous.bottom * size)
                    if previous.heading:
                        level = NO_BREAK
                atoms.append((height, gap, level, index, part))
                for height, level, part in pieces[1:]:
                    atoms.append((height, 0.0, level, index, part))
                previous = block
            cached = self._atoms[key] = (atoms, fits)
        return cached

    def tighten_tables(self, width, size, limit):
        """Give every table taller than `limit` compact rows."""
        changed = [block.tighten(width, size, limit) for block in self.blocks if block.kind == 'table']
        if any(changed):
            self._atoms.clear()
        return any(changed)

    def divide_tables(self, width, size, limit):
        """Divide every table taller than `limit` into parts that fit it."""
        blocks = []
        for block in self.blocks:
            blocks.extend(block.divided(width, size, limit) if block.kind == 'table' else [block])
        changed = len(blocks) != len(self.blocks)
        if changed:
            self.blocks = blocks
            self._atoms.clear()
        return changed


def pack(atoms, height, columns):
    """Fill columns of `height` in reading order. Returns (column starts, fits)."""
    starts, fits = [0], True
    index, start, used = 0, 0, 0.0
    count = len(atoms)
    while index < count:
        atom = atoms[index]
        total = used + atom[0] + (atom[1] if index > start else 0.0)
        if total <= height:
            used = total
            index += 1
            continue
        need = CARD_BREAK if len(starts) % columns == 0 else COLUMN_BREAK
        at = index
        while at > start and atoms[at][2] < need:
            at -= 1
        if at == start:
            # Nothing here may break: let it run long and report the misfit.
            fits = False
            used = total
            index += 1
            continue
        starts.append(at)
        start = index = at
        used = 0.0
    return starts, fits


# --- Card frame -------------------------------------------------------------
_EM_SIZE = re.compile(r'font-size:\s*([0-9.]+)em')


class Frame:
    """The fixed parts of one item's cards: title, badges and footer."""

    def __init__(self, name, badge, meta_left, meta_right, footer_rows):
        # All in bold; the title and badge in capitals. Kept as markup: markup_widths measures it at each size.
        self.title = {False: name, True: name + ' 8/8'}
        self.badge = badge
        self.meta = [text for text in (meta_left, meta_right) if text]
        self.footer = []
        for texts, margin in footer_rows:
            # Some prices use an enlarged symbol, which makes that row taller.
            enlarged = max([1.0] + [float(value) for text in texts for value in _EM_SIZE.findall(str(text))])
            self.footer.append(([str(text) for text in texts if text], enlarged, margin))
        self._room, self._usable = {}, {}

    @staticmethod
    def _row_lines(spans, size, room):
        """Lines taken by a row of text spans pushed to opposite edges."""
        return max(1, math.ceil(sum(markup_width(text, size, True) for text in spans) / room))

    def height(self, layout, size, split):
        """Height in px of everything on the card that is not rules text."""
        ratio = shrink_ratio(size)
        width = content_width(layout)
        icon = max(size * 2.9, 12)
        title_size = max(size * 1.04, 7)
        small = max(size * 0.70, SMALL_PRINT)
        box = width - icon - max(size, 2)
        title_room = max(box - 8 - markup_width(self.badge, title_size, True, True), title_size)
        title_lines = max(count_lines(markup_widths(self.title[split], title_size, True, True), title_room), 1)
        title_box = (title_lines * title_size * round(0.95 + ratio * 0.15, 2) + round(ratio * 4, 1)
                     + self._row_lines(self.meta, small, box) * small * _LINE_NORMAL)
        header = max(icon, title_box) + round(ratio * 2, 1)
        divider = round(3 + ratio * 7, 1) + 2 * round(0.5 + ratio * 5.5, 1)
        footer = 7.0  # 6px padding and a 1px rule, present even when empty
        for spans, enlarged, margin in self.footer:
            footer += self._row_lines(spans, small, width) * small * _LINE_NORMAL * enlarged + margin
        return header + divider + footer

    def room(self, layout, size, split):
        """Height of the rules text area at `size`; `split` cards carry a part number."""
        key = (layout, size, split)
        room = self._room.get(key)
        if room is None:
            room = self._room[key] = (CARD_HEIGHT[layout] - 2 * BORDER - 2 * PADDING[layout][0]
                                      - self.height(layout, size, split))
        return room

    def usable(self, layout, size, split):
        """Column height the planner may fill at `size`."""
        # The fit script counts the last block's bottom margin and 2px of padding.
        return self.room(layout, size, split) * (1 - SAFETY) - 2.0 - 0.4 * size


def frame_for(item, footer_rows):
    page = f"p.{item.get('page', '')}" if item.get('page') else ''
    source = f"{item.get('source', 'UNK')} {page}".strip()
    return Frame(str(item.get('name', 'UNKNOWN')), str(item.get('rarity_badge', '')),
                 str(item.get('meta_left', '')), source, footer_rows)


# --- Planning ---------------------------------------------------------------
class Plan:
    """One item's cards: `cards` holds each card's entries in reading order."""

    def __init__(self, layout, columns, cards, font, frame):
        self.layout, self.columns, self.cards, self.font, self.frame = layout, columns, cards, font, frame

    def fonts(self, sizes=None):
        """The size the planner expects each card to be fitted at."""
        sizes = sizes or font_sizes(EMERGENCY_FONT)
        split = len(self.cards) > 1
        return [best_font(Content([make_block(entry) for entry in card]), self.frame, self.layout, self.columns,
                          1, sizes, split) or sizes[-1] for card in self.cards]


def columns_needed(content, frame, layout, columns, size, split):
    """(columns the content fills at `size`, nothing unbreakable overflows, tables fit the width)."""
    atoms, width_fits = content.atoms(column_width(layout, columns), size)
    starts, fits = pack(atoms, frame.usable(layout, size, split), columns)
    return len(starts), fits, width_fits


def fits_cards(content, frame, layout, columns, size, cards, split=None):
    needed, fits, width_fits = columns_needed(content, frame, layout, columns, size, cards > 1 if split is None else split)
    return fits and width_fits and needed <= cards * columns


def best_font(content, frame, layout, columns, cards, sizes, split=None):
    """Largest size at which the content fits on `cards` cards, or None."""
    if fits_cards(content, frame, layout, columns, sizes[0], cards, split):
        return sizes[0]
    if not fits_cards(content, frame, layout, columns, sizes[-1], cards, split):
        return None
    low, high = 0, len(sizes) - 1  # sizes[low] does not fit, sizes[high] does
    while high - low > 1:
        middle = (low + high) // 2
        if fits_cards(content, frame, layout, columns, sizes[middle], cards, split):
            high = middle
        else:
            low = middle
    return sizes[high]


def cards_needed(content, frame, layout, columns, size):
    """(fewest cards that hold the content at `size`, nothing is too tall, no table is too wide)."""
    needed, fits, width_fits = columns_needed(content, frame, layout, columns, size, False)
    cards = max(1, math.ceil(needed / columns))
    if cards > 1:
        # Split cards carry a part number that may lengthen the title.
        needed, fits, width_fits = columns_needed(content, frame, layout, columns, size, True)
        cards = max(cards, math.ceil(needed / columns))
    return cards, fits, width_fits


# How far from the even point (as a share of one card's content) a card may
# end so that it ends between two blocks instead of inside a paragraph.
WHOLE_BLOCK_REACH = 0.15


def _even_points(atoms, limit, columns, cards, reach=WHOLE_BLOCK_REACH):
    """Card starts that share the content out as evenly as whole blocks allow, or None."""
    total, running = [], 0.0
    for height, gap, *_ in atoms:
        total.append(running)  # content above this atom
        running += height + gap
    inside = reach * running / cards  # cost of ending a card mid-paragraph
    breaks = [index for index in range(1, len(atoms)) if atoms[index][2] == CARD_BREAK]
    budget = [400]  # packing attempts; unbreakable tables can make the even point impossible

    def holds(start, end):
        budget[0] -= 1
        starts, fits = pack(atoms[start:end], limit, columns)
        return fits and len(starts) <= columns

    def place(card, last):
        if card == cards:
            return [] if holds(last, len(atoms)) else None
        target = running * card / cards
        ranked = sorted((index for index in breaks if index > last),
                        key=lambda index: abs(total[index] - target) + (inside if atoms[index][4] else 0.0))
        for index in ranked[:8]:
            if budget[0] <= 0:
                return None
            if holds(last, index):
                rest = place(card + 1, index)
                if rest is not None:
                    return [index] + rest
        return None

    return place(1, 0)


def _split_points(atoms, limit, columns, cards):
    """Atom indexes where each later card starts, filling all cards evenly."""
    for reach in (WHOLE_BLOCK_REACH, 0.0):
        even = _even_points(atoms, limit, columns, cards, reach)
        if even is not None:
            return even
    best, _ = pack(atoms, limit, columns)
    low, high = sum(atom[0] for atom in atoms) / (cards * columns), limit
    for _ in range(14):
        middle = (low + high) / 2
        starts, fits = pack(atoms, middle, columns)
        if fits and len(starts) <= cards * columns:
            best, high = starts, middle
        else:
            low = middle
    return [best[index] for index in range(columns, len(best), columns)]


def _depth_units(text):
    """The text cut at white space, never inside a {@tag ...}.

    Punctuation that follows a tag stays attached to it, so joining the units
    with single spaces gives back the text.
    """
    units, start, depth = [], None, 0
    for match in re.finditer(r'\S+', text):
        if start is None:
            start = match.start()
        depth += match.group().count('{') - match.group().count('}')
        if depth <= 0:
            units.append(text[start:match.end()])
            start, depth = None, 0
    if start is not None:
        units.append(text[start:])
    return units


SENTENCE_REACH = 16  # words to look back for a sentence end


def split_text(block, lines, width, size, sentence=True):
    """Split a paragraph's source text after about `lines` rendered lines."""
    entry = block.entry
    raw = entry if isinstance(entry, str) else entry.get('entry', '')
    units = _depth_units(str(raw))
    if len(units) < 2:
        return None
    space = word_widths([(False, 0, 'x', 0), (True, 0, 'x', 0)], size)[1][0]
    widths, owner = [], []
    run_in = not isinstance(entry, str) and entry.get('type') == 'run_in'
    if run_in:
        # The heading shares the first line with the first words.
        widths = word_widths(measure_words(_run_in_heading(entry)), size)
        owner = [0] * len(widths)
    for number, unit in enumerate(units):
        for position, (glue, word) in enumerate(word_widths(measure_words(clean_tags(unit)), size)):
            widths.append((space if position == 0 and widths else glue, word))
            owner.append(number)
    ends = line_ends(widths, block.text_limit(width, size))
    if not ends:
        return None
    last = ends[min(lines, len(ends)) - 1]
    cut = owner[last] if last < len(owner) else len(units) - 1
    cut = min(max(cut, 1), len(units) - 1)
    # Prefer to stop at the end of a sentence within the last couple of lines.
    for earlier in range(cut, max(cut - SENTENCE_REACH, 1) - 1, -1) if sentence else ():
        if units[earlier - 1].rstrip('")\u201d\u2019').endswith(('.', '!', '?', ':', ';')):
            cut = earlier
            break
    first, second = ' '.join(units[:cut]), ' '.join(units[cut:])
    if isinstance(entry, str):
        return first, second
    head, tail = dict(entry), dict(entry)
    head['entry'], tail['entry'] = first, second
    if run_in:
        return head, second
    # The continuation lines up with the text above it, without a new bullet.
    tail['type'] = 'indented_string'
    return head, tail


def divide(blocks, atoms, points, width, size, sentence=True):
    """Turn card boundaries (atom indexes) into one entry list per card."""
    cuts = {}
    for point in points:
        cuts.setdefault(atoms[point][3], []).append(atoms[point][4])
    cards = [[]]
    for index, block in enumerate(blocks):
        entry, done = block.entry, 0
        for part in cuts.get(index, ()):
            pieces = None
            if part and block.kind == 'text':
                pieces = split_text(make_block(entry) if done else block, part - done, width, size, sentence)
            if pieces is not None:
                cards[-1].append(pieces[0])
                entry, done = pieces[1], part
            # A boundary before the block, or text that cannot be divided,
            # moves the whole remainder to the next card.
            cards.append([])
        cards[-1].append(entry)
    return [card for card in cards if card]


# The standard size. An item is a portrait card when it fits portrait at this
# size or larger in as few cards as any layout needs. Landscape is for items
# that cannot: longer rules, which then read in two short-lined columns, and
# tables too wide for the portrait column.
PORTRAIT_FONT = 8.5
PORTRAIT, TWO_COLUMN, WIDE = ('portrait', 1), ('landscape', 2), ('landscape', 1)
# Set to a list to record (item name, Plan) for every planned item.
plan_log = None


def _layout_rules(item, entries, content):
    """(layout the data insists on or None, whether one long-lined column is an option)."""
    from card_engine import get_table_metrics
    columns, characters, widest_cell, has_table = get_table_metrics(entries)
    flags = [entry for entry in entries if isinstance(entry, dict)]
    stat_table = has_table and columns == 6 and characters < 150
    wide_table = has_table and not stat_table and (columns >= 4 or (columns == 3 and widest_cell > 60))
    forced = None
    if any(entry.get('_force_landscape') for entry in flags):
        forced = WIDE
    elif any(entry.get('_force_portrait') for entry in flags):
        forced = PORTRAIT
    # A monster's ability table has four narrow columns; it is not a wide table.
    return forced, has_table, wide_table and item.get('_data_type') != 'monster'


def _choose(content, frame, rules, sizes):
    """Pick the layout: (everything fits, cards, layout, columns).

    1. Fewest cards at the readable size wins.
    2. Among those, portrait wins if it fits at the standard size.
    3. Otherwise the layout that prints largest; two columns on a tie.
    A layout too narrow for a table ranks below one that is only too short:
    a tall table can be tightened or divided, a wide one cannot be narrowed.
    """
    forced, has_table, wide_option = rules
    floor = sizes[-1]
    results = {}

    def measure(option):
        if option not in results:
            cards, fits, width_fits = cards_needed(content, frame, option[0], option[1], floor)
            results[option] = (width_fits and fits, width_fits, cards)
        return results[option]

    if forced is not None and measure(forced)[0]:
        return (True, measure(forced)[2]) + forced
    options = [TWO_COLUMN, PORTRAIT] + ([WIDE] if wide_option or forced == WIDE else [])
    for option in options:
        measure(option)
    if has_table and not any(results[option][0] for option in options):
        # One wide column may hold whole a table the narrower columns cannot.
        options.append(WIDE)
        measure(WIDE)
    fitting = [option for option in options if results[option][0]]
    if not fitting:
        return None  # a table is too tall or too wide everywhere: see _fit_tables
    fewest = min(results[option][2] for option in fitting)
    fitting = [option for option in fitting if results[option][2] == fewest]
    if PORTRAIT in fitting and (len(fitting) == 1 or fits_cards(content, frame, 'portrait', 1, PORTRAIT_FONT, fewest)):
        return (True, fewest) + PORTRAIT
    if len(fitting) > 1:
        fonts = {option: best_font(content, frame, option[0], option[1], fewest, sizes) or floor for option in fitting}
        largest = max(fonts.values())
        fitting = [option for option in fitting if fonts[option] == largest]
    return (True, fewest) + fitting[0]


def _fit_tables(entries, frame, forced, sizes, shared=None):
    """Lay out an item whose tables no layout holds whole.

    Every layout is tried on its own copy: the tables too tall for a column
    first get tighter rows, and only if that is not enough are they divided,
    each part repeating the column headers. Returns (content, fits, cards,
    layout, columns) for the layout that keeps tables whole if any does, then
    needs the fewest cards, then prints largest.
    """
    floor = sizes[-1]
    best = None
    for option in (TWO_COLUMN, PORTRAIT, WIDE):
        content = Content([_block(entry, shared) for entry in entries])
        width, limit = column_width(*option), frame.usable(option[0], floor, True)
        content.tighten_tables(width, floor, limit)
        cards, fits, width_fits = cards_needed(content, frame, option[0], option[1], floor)
        whole = fits and width_fits
        if not whole and content.divide_tables(width, floor, limit):
            cards, fits, width_fits = cards_needed(content, frame, option[0], option[1], floor)
        font = best_font(content, frame, option[0], option[1], cards, sizes) or 0.0
        key = (width_fits, fits, whole, option == forced, -cards, font)
        if best is None or key > best[0]:
            best = (key, content, fits and width_fits, cards) + option
    return best[1:]


def _block(entry, shared):
    """make_block, with one block per entry kept in `shared` and handed out again.

    A block caches its measured words and lines per size, and the planner builds
    content for the same entries again and again (each layout, each part of a
    split item). Only tables are changed after they are made (tighter rows, divided
    parts), so a table always gets a block of its own.
    """
    if shared is None:
        return make_block(entry)
    kept = shared.get(id(entry))
    if kept is not None and kept[0] is entry:
        return kept[1]
    block = make_block(entry)
    if block.kind != 'table':
        shared[id(entry)] = (entry, block)
    return block


# --- The search in JavaScript (layout_planner.js) ----------------------------
# The search for an item's layout, size and card ends (_choose, best_font, _split_points) runs in
# layout_planner.js where a JavaScript engine is at hand: it is most of the time a deck takes to make, and
# JavaScript runs it many times faster than Python. Python prepares the item and builds its cards, as before.
def _js_number(value):
    """A size as JavaScript writes the number (10.0 -> '10'), to key per-size values for the planner."""
    text = repr(float(value))
    return text[:-2] if text.endswith('.0') else text


def planner_env():
    """What layout_planner.js needs to work every number out as this module does."""
    rounded = {}
    for size in font_sizes(EMERGENCY_FONT):
        ratio = shrink_ratio(size)
        rounded[_js_number(size)] = [line_height(size), round(0.95 + ratio * 0.15, 2), round(ratio * 4, 1), round(ratio * 2, 1),
                                     round(3 + ratio * 7, 1), round(0.5 + ratio * 5.5, 1)]
    return {'regular': font_metrics.REGULAR, 'bold': font_metrics.BOLD, 'italic': font_metrics.ITALIC, 'units': _UNITS,
            'space': _SPACE, 'fallback': _FALLBACK, 'bullet': font_metrics.REGULAR['•'], 'sizes': font_sizes(READABLE_FONT),
            'cardWidth': CARD_WIDTH, 'cardHeight': CARD_HEIGHT, 'padding': {k: list(v) for k, v in PADDING.items()},
            'border': BORDER, 'columnGap': COLUMN_GAP, 'lineNormal': _LINE_NORMAL, 'smallPrint': SMALL_PRINT,
            'safety': SAFETY, 'cellPadding': _CELL_PADDING, 'tableFont': _TABLE_FONT, 'portraitFont': PORTRAIT_FONT,
            'wholeBlockReach': WHOLE_BLOCK_REACH, 'rounded': rounded}


def _words_input(words):
    return [list(word) for word in words]


def _block_input(block):
    if block.kind == 'text':
        return {'k': 't', 'words': [_words_input(words) for words in block._words], 'indent': block.indent,
                'bullet': bool(block.bullet), 'top': block.top, 'bottom': block.bottom, 'heading': bool(block.heading),
                'splittable': bool(block.splittable)}
    cell = lambda c: [_words_input(_measured_words(c[0][0], bool(c[0][1]), False)), bool(c[1])]
    return {'k': 'b', 'caption': _words_input(_measured_words(block.caption, True, False)) if block.caption else None,
            'header': [cell(c) for c in block.header] if block.header else None,
            'rows': [[cell(c) for c in row] for row in block.rows], 'columns': block.columns, 'share': block.share,
            'rigid': [bool(r) for r in block.rigid], 'rule': block.rule, 'compact': bool(block.compact)}


def plan_input(content, frame, rules):
    """One item as layout_planner.js takes it: its blocks with their words measured, its frame and rules."""
    words = lambda text, upper=False: _words_input(_measured_words(text, True, upper))
    forced, has_table, wide_option = rules
    return {'blocks': [_block_input(block) for block in content.blocks],
            'frame': {'title': [words(frame.title[False], True), words(frame.title[True], True)], 'badge': words(frame.badge, True),
                      'meta': [words(text) for text in frame.meta],
                      'footer': [[[words(text) for text in spans], enlarged, margin] for spans, enlarged, margin in frame.footer]},
            'rules': [list(forced) if forced is not None else None, bool(has_table), bool(wide_option)]}


# Set where a JavaScript engine is at hand (the Android app): called with a JSON list of plan_input()s, it
# returns the JSON list of layout_planner.js's answers. None: the search runs here, in Python.
PLANNER = None
# Items are handed to PLANNER in batches of about this much JSON (an engine in another process takes it in one message).
PLANNER_BATCH = 400_000


def plan_items(requests, readable=None):
    """plan_item for each (item, entries, footer_rows): the same plans. With PLANNER, the search runs there,
    many items at a time."""
    if PLANNER is None or readable is not None or WIDTH_MODEL != 'widest':
        return [plan_item(item, entries, footer_rows, readable) for item, entries, footer_rows in requests]
    import json
    prepared = [_prepare(item, entries, footer_rows, None) for item, entries, footer_rows in requests]
    answers, batch, size = [], [], 0

    def send():
        nonlocal batch, size
        if batch:
            answers.extend(json.loads(PLANNER('[' + ','.join(batch) + ']')))
        batch, size = [], 0

    try:
        for step in prepared:
            text = json.dumps(plan_input(step[3], step[4], step[5]), separators=(',', ':'))
            if size + len(text) > PLANNER_BATCH:
                send()
            batch.append(text); size += len(text)
        send()
        if len(answers) != len(prepared):
            raise RuntimeError('The layout planner answered for a different number of items')
    except Exception:
        # The engine failed (it runs in another process the system may end): these items are searched here.
        return [_finish(*step, _choose(step[3], step[4], step[5], step[2]), None) for step in prepared]
    plans = []
    for (item, entries, sizes, content, frame, rules, shared), answer in zip(prepared, answers):
        choice = None if answer is None else (answer['fits'], answer['cards'], answer['layout'], answer['columns'])
        found = (float(answer['font']), answer['points']) if answer is not None and answer['cards'] > 1 else None
        plans.append(_finish(item, entries, sizes, content, frame, rules, shared, choice, found))
    return plans


def _prepare(item, entries, footer_rows, readable):
    sizes = font_sizes(READABLE_FONT if readable is None else readable)
    shared = {}
    content = Content([_block(entry, shared) for entry in entries])
    frame = frame_for(item, footer_rows)
    rules = _layout_rules(item, entries, content)
    return item, entries, sizes, content, frame, rules, shared


def plan_item(item, entries, footer_rows, readable=None):
    """Choose the layout for one item and split its entries into cards."""
    item, entries, sizes, content, frame, rules, shared = _prepare(item, entries, footer_rows, readable)
    return _finish(item, entries, sizes, content, frame, rules, shared, _choose(content, frame, rules, sizes), None)


def _finish(item, entries, sizes, content, frame, rules, shared, choice, found):
    """The plan from the search's answer: `choice` as _choose gives it, `found` the font and card ends
    layout_planner.js found for an item of several cards (None: found here)."""
    floor = sizes[-1]
    if choice is None:
        content, fits, cards, layout, columns = _fit_tables(entries, frame, rules[0], sizes, shared)
        found = None
    else:
        fits, cards, layout, columns = choice
    if cards == 1:
        plan = Plan(layout, columns, [[block.entry for block in content.blocks]], None, frame)
    else:
        # Unbreakable content taller than a card leaves no fitting size; the fit
        # script then shrinks that card below the readable size instead of clipping.
        width = column_width(layout, columns)
        if found is None:
            font = best_font(content, frame, layout, columns, cards, sizes) or floor
            atoms, _ = content.atoms(width, font)
            points = _split_points(atoms, frame.usable(layout, font, True), columns, cards)
        else:
            font, points = found
            atoms, _ = content.atoms(width, font)
        parts = divide(content.blocks, atoms, points, width, font)
        if fits and not all(fits_cards(Content([_block(entry, shared) for entry in part]), frame, layout, columns,
                                       floor, 1, True) for part in parts):
            # Ending on a sentence pushed too much onto the next card.
            parts = divide(content.blocks, atoms, points, width, font, sentence=False)
        plan = Plan(layout, columns, parts, font, frame)
    if plan_log is not None:
        plan_log.append((item.get('name'), plan))
    return plan
