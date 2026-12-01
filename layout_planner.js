(env) => {
    // The layout planner's search (card_layout.py), run where JavaScript is fast: which layout an item takes, on how
    // many cards, at what size, and where each card ends. Python prepares each item (its entries' blocks with every
    // word measured once, its frame, the rules its data sets) and builds the cards from the answer, as before; only
    // the search is here. Every number is worked out as card_layout.py works it out, in the same order, so the answer
    // is the same; the values Python rounds to decimals (round(x, 2)) come precomputed per size in `env`.
    //
    // env: {regular, bold, italic: {char: units}, units, space, fallback, bullet (units), sizes (READABLE_FONT up),
    //       cardWidth, cardHeight, padding, border, columnGap, lineNormal, smallPrint, safety, cellPadding, tableFont,
    //       portraitFont, wholeBlockReach, rounded: {size: [lineHeight, titleLead, titleGap, headerGap, divider, dividerPad]}}
    // An item: {blocks: [text {k:'t', words: [[glue, face, text, units], ...] per segment, indent, bullet, top, bottom,
    //   heading, splittable} | table {k:'b', caption, header, rows, columns, share, rigid, rule, compact}],
    //   frame: {title: [words, words when split], badge, meta: [words], footer: [[[words], enlarged, margin]]},
    //   rules: [forced [layout, columns] or null, hasTable, wideOption]}
    // Its answer: null (the tables fit no layout: Python's _fit_tables lays it out) or
    //   {fits, cards, layout, columns, font, points} (font and points only when cards > 1).
    const FACES = [env.regular, env.bold, env.italic];
    const NO_BREAK = 0, COLUMN_BREAK = 1, CARD_BREAK = 2;
    const hintedCache = new Map();

    const contentWidth = (layout) => env.cardWidth[layout] - 2 * env.border - 2 * env.padding[layout][1];
    const columnWidth = (layout, columns) => (contentWidth(layout) - env.columnGap * (columns - 1)) / columns;
    const lineHeight = (size) => env.rounded[size][0];

    const hinted = (face, text, pixels) => {
        const key = face + '|' + pixels + '|' + text;
        let width = hintedCache.get(key);
        if (width === undefined) {
            const table = FACES[face];
            width = 0;
            for (const char of text) { const u = table[char]; width += Math.floor((u === undefined ? env.fallback : u) * pixels / env.units + 0.5); }
            hintedCache.set(key, width);
        }
        return width;
    };
    // card_layout.word_widths with WIDTH_MODEL 'widest': [[space before, width], ...]; joined pieces merged.
    const wordWidths = (words, size) => {
        const pixels = Math.trunc(size + 0.5), scale = size / env.units;
        const space = Math.max(env.space * scale, Math.floor(env.space * pixels / env.units + 0.5));
        const result = [];
        for (const [glue, face, text, units] of words) {
            const width = Math.max(units * scale, hinted(face, text, pixels));
            if (glue === null && result.length) result[result.length - 1] = [result[result.length - 1][0], result[result.length - 1][1] + width];
            else result.push([glue ? space : 0.0, width]);
        }
        return result;
    };
    const textWidth = (words, size) => {
        const widths = wordWidths(words, size);
        let total = 0;
        for (const [glue, width] of widths) total += glue + width;
        return total - (widths.length ? widths[0][0] : 0);
    };
    const countLines = (widths, limit) => {
        if (!widths.length) return 0;
        let lines = 1, used = 0.0;
        for (const [glue, width] of widths) {
            if (used && used + glue + width <= limit) { used += glue + width; continue; }
            if (used) lines += 1;
            if (width > limit && limit > 0) {
                const extra = Math.ceil(width / limit) - 1;
                lines += extra; used = width - extra * limit;
            } else used = width;
        }
        return lines;
    };
    const BULLET = [[false, 0, '•', env.bullet]];

    class TextBlock {
        constructor(b) {
            Object.assign(this, b); this.kind = 'text'; this.segments = b.words.length; this.empty = !b.words.length;
            this._pieces = new Map(); this._widths = new Map();
        }
        lead(size) { return this.top * size; }
        textLimit(width, size) {
            let room = width - this.indent * size;
            if (this.bullet) room -= textWidth(BULLET, size) + 0.4 * size;
            return Math.max(room, size);
        }
        lines(width, size) {
            const limit = this.textLimit(width, size);
            let widths = this._widths.get(size);
            if (widths === undefined) { widths = this.words.map(words => wordWidths(words, size)); this._widths.set(size, widths); }
            let count = 0;
            for (const segment of widths) count += countLines(segment, limit);
            return Math.max(count, 1);
        }
        pieces(width, size) {
            const key = width + '|' + size;
            let pieces = this._pieces.get(key);
            if (pieces === undefined) {
                const count = this.lines(width, size), line = lineHeight(size);
                const level = this.splittable ? CARD_BREAK : COLUMN_BREAK;
                if (this.segments > 1) pieces = [[count * line + 0.4 * size * (this.segments - 1), CARD_BREAK, 0]];
                else if (count < 4) pieces = [[count * line, CARD_BREAK, 0]];
                else {
                    pieces = [[2 * line, CARD_BREAK, 0]];
                    for (let n = 2; n < count - 2; n++) pieces.push([line, level, n]);
                    pieces.push([2 * line, level, count - 2]);
                }
                this._pieces.set(key, pieces);
            }
            return [pieces, true];
        }
    }

    class TableBlock {
        constructor(b) {
            Object.assign(this, b); this.kind = 'table'; this.empty = false; this.top = 0.0; this.bottom = 0.4;
            this.heading = false; this.splittable = true; this._pieces = new Map(); this._cellWidths = new Map();
        }
        lead(size) { return this.caption ? 6.0 : 0.0; }
        measured(size) {
            let rows = this._cellWidths.get(size);
            if (rows === undefined) {
                const cellSize = env.tableFont * size;
                rows = (this.header ? [this.header] : []).concat(this.rows).map(row => row.map(([words, nowrap]) => [wordWidths(words, cellSize), nowrap]));
                this._cellWidths.set(size, rows);
            }
            return rows;
        }
        columnWidths(rows, width) {
            const edge = env.cellPadding + this.rule;
            const low = new Array(this.columns).fill(edge), high = new Array(this.columns).fill(edge);
            for (const row of rows) {
                row.forEach(([widths, nowrap], index) => {
                    let full = 0;
                    for (const [glue, word] of widths) full += glue + word;
                    full = full - (widths.length ? widths[0][0] : 0) + edge;
                    let least;
                    if (nowrap || this.rigid[index]) least = full;
                    else { let longest = 0.0; for (const [, word] of widths) if (word > longest) longest = word; least = (widths.length ? longest : 0.0) + edge; }
                    if (least > low[index]) low[index] = least;
                    if (full > high[index]) high[index] = full;
                });
            }
            if (!this.columns) return [[], true];
            const sum = (list) => { let s = 0; for (const v of list) s += v; return s; };
            if (sum(low) > width + 1.5) return [low, false];
            const widths = this.share.map((share, index) => share ? Math.max(share * width, low[index]) : null);
            const free = [];
            widths.forEach((value, index) => { if (value === null) free.push(index); });
            let taken = 0; for (const value of widths) if (value) taken += value;
            const rest = width - taken;
            if (free.length) {
                let least = 0, most = 0;
                for (const i of free) least += low[i];
                for (const i of free) most += high[i];
                if (rest >= most) for (const i of free) widths[i] = high[i] + (rest - most) * (most ? high[i] / most : 1 / free.length);
                else if (rest > least) { const spread = (rest - least) / (most - least); for (const i of free) widths[i] = low[i] + (high[i] - low[i]) * spread; }
                else for (const i of free) widths[i] = low[i];
            }
            return [widths, true];
        }
        pieces(width, size) {
            const key = width + '|' + size;
            let cached = this._pieces.get(key);
            if (cached === undefined) {
                const rows = this.measured(size);
                const [columns, fits] = this.columnWidths(rows, width);
                const line = env.tableFont * lineHeight(size), inset = env.cellPadding + this.rule;
                const heights = rows.map(row => {
                    let lines = 1;
                    row.forEach(([widths, nowrap], index) => {
                        if (!nowrap && index < columns.length) lines = Math.max(lines, countLines(widths, Math.max(columns[index] - inset, 1)));
                    });
                    return lines * line + (this.compact ? 2.0 : 4.0) + this.rule;
                });
                let first = this.rule;
                if (this.caption) first += Math.max(countLines(wordWidths(this.caption, size), width), 1) * lineHeight(size) + 0.4 * size;
                if (this.header) first += heights.shift();
                const body = heights.length ? heights : [0.0];
                const pieces = [[first + body[0], CARD_BREAK, 0]];
                body.forEach((height, number) => { if (number) pieces.push([height, NO_BREAK, number]); });
                cached = [pieces, fits];
                this._pieces.set(key, cached);
            }
            return cached;
        }
    }

    class Content {
        constructor(blocks) { this.blocks = blocks; this._atoms = new Map(); }
        atoms(width, size) {
            const key = width + '|' + size;
            let cached = this._atoms.get(key);
            if (cached === undefined) {
                const atoms = []; let fits = true, previous = null;
                this.blocks.forEach((block, index) => {
                    if (block.empty) return;
                    const [pieces, blockFits] = block.pieces(width, size);
                    fits = fits && blockFits;
                    let [height, level, part] = pieces[0], gap;
                    if (previous === null) gap = 0.0;
                    else {
                        gap = Math.max(block.lead(size), previous.bottom * size);
                        if (previous.heading) level = NO_BREAK;
                    }
                    atoms.push([height, gap, level, index, part]);
                    for (let i = 1; i < pieces.length; i++) atoms.push([pieces[i][0], 0.0, pieces[i][1], index, pieces[i][2]]);
                    previous = block;
                });
                cached = [atoms, fits];
                this._atoms.set(key, cached);
            }
            return cached;
        }
    }

    const pack = (atoms, height, columns) => {
        const starts = [0]; let fits = true, index = 0, start = 0, used = 0.0;
        const count = atoms.length;
        while (index < count) {
            const atom = atoms[index];
            const total = used + atom[0] + (index > start ? atom[1] : 0.0);
            if (total <= height) { used = total; index += 1; continue; }
            const need = starts.length % columns === 0 ? CARD_BREAK : COLUMN_BREAK;
            let at = index;
            while (at > start && atoms[at][2] < need) at -= 1;
            if (at === start) { fits = false; used = total; index += 1; continue; }
            starts.push(at); start = index = at; used = 0.0;
        }
        return [starts, fits];
    };

    class Frame {
        constructor(f) { Object.assign(this, f); this._room = new Map(); }
        rowLines(spans, size, room) {
            let total = 0;
            for (const words of spans) total += textWidth(words, size);
            return Math.max(1, Math.ceil(total / room));
        }
        height(layout, size, split) {
            const [, titleLead, titleGap, headerGap, divider, dividerPad] = env.rounded[size];
            const width = contentWidth(layout);
            const icon = Math.max(size * 2.9, 12), titleSize = Math.max(size * 1.04, 7), small = Math.max(size * 0.70, env.smallPrint);
            const box = width - icon - Math.max(size, 2);
            const titleRoom = Math.max(box - 8 - textWidth(this.badge, titleSize), titleSize);
            const titleLines = Math.max(countLines(wordWidths(this.title[split ? 1 : 0], titleSize), titleRoom), 1);
            const titleBox = titleLines * titleSize * titleLead + titleGap + this.rowLines(this.meta, small, box) * small * env.lineNormal;
            const header = Math.max(icon, titleBox) + headerGap;
            const dividerHeight = divider + 2 * dividerPad;
            let footer = 7.0;
            for (const [spans, enlarged, margin] of this.footer) footer += this.rowLines(spans, small, width) * small * env.lineNormal * enlarged + margin;
            return header + dividerHeight + footer;
        }
        room(layout, size, split) {
            const key = layout + '|' + size + '|' + split;
            let room = this._room.get(key);
            if (room === undefined) {
                room = env.cardHeight[layout] - 2 * env.border - 2 * env.padding[layout][0] - this.height(layout, size, split);
                this._room.set(key, room);
            }
            return room;
        }
        usable(layout, size, split) { return this.room(layout, size, split) * (1 - env.safety) - 2.0 - 0.4 * size; }
    }

    const columnsNeeded = (content, frame, layout, columns, size, split) => {
        const [atoms, widthFits] = content.atoms(columnWidth(layout, columns), size);
        const [starts, fits] = pack(atoms, frame.usable(layout, size, split), columns);
        return [starts.length, fits, widthFits];
    };
    const fitsCards = (content, frame, layout, columns, size, cards, split = null) => {
        const [needed, fits, widthFits] = columnsNeeded(content, frame, layout, columns, size, split === null ? cards > 1 : split);
        return fits && widthFits && needed <= cards * columns;
    };
    const bestFont = (content, frame, layout, columns, cards, sizes, split = null) => {
        if (fitsCards(content, frame, layout, columns, sizes[0], cards, split)) return sizes[0];
        if (!fitsCards(content, frame, layout, columns, sizes[sizes.length - 1], cards, split)) return null;
        let low = 0, high = sizes.length - 1;
        while (high - low > 1) {
            const middle = (low + high) >> 1;
            if (fitsCards(content, frame, layout, columns, sizes[middle], cards, split)) high = middle; else low = middle;
        }
        return sizes[high];
    };
    const cardsNeeded = (content, frame, layout, columns, size) => {
        let [needed, fits, widthFits] = columnsNeeded(content, frame, layout, columns, size, false);
        let cards = Math.max(1, Math.ceil(needed / columns));
        if (cards > 1) {
            [needed, fits, widthFits] = columnsNeeded(content, frame, layout, columns, size, true);
            cards = Math.max(cards, Math.ceil(needed / columns));
        }
        return [cards, fits, widthFits];
    };

    const evenPoints = (atoms, limit, columns, cards, reach) => {
        const total = []; let running = 0.0;
        for (const [height, gap] of atoms) { total.push(running); running += height + gap; }
        const inside = reach * running / cards;
        const breaks = [];
        for (let index = 1; index < atoms.length; index++) if (atoms[index][2] === CARD_BREAK) breaks.push(index);
        const budget = [400];
        const holds = (start, end) => {
            budget[0] -= 1;
            const [starts, fits] = pack(atoms.slice(start, end), limit, columns);
            return fits && starts.length <= columns;
        };
        const place = (card, last) => {
            if (card === cards) return holds(last, atoms.length) ? [] : null;
            const target = running * card / cards;
            const ranked = breaks.filter(index => index > last)
                .map(index => [index, Math.abs(total[index] - target) + (atoms[index][4] ? inside : 0.0)])
                .sort((a, b) => a[1] - b[1]).map(([index]) => index);
            for (const index of ranked.slice(0, 8)) {
                if (budget[0] <= 0) return null;
                if (holds(last, index)) {
                    const rest = place(card + 1, index);
                    if (rest !== null) return [index].concat(rest);
                }
            }
            return null;
        };
        return place(1, 0);
    };
    const splitPoints = (atoms, limit, columns, cards) => {
        for (const reach of [env.wholeBlockReach, 0.0]) {
            const even = evenPoints(atoms, limit, columns, cards, reach);
            if (even !== null) return even;
        }
        let [best] = pack(atoms, limit, columns);
        let total = 0; for (const atom of atoms) total += atom[0];
        let low = total / (cards * columns), high = limit;
        for (let i = 0; i < 14; i++) {
            const middle = (low + high) / 2;
            const [starts, fits] = pack(atoms, middle, columns);
            if (fits && starts.length <= cards * columns) { best = starts; high = middle; } else low = middle;
        }
        const points = [];
        for (let index = columns; index < best.length; index += columns) points.push(best[index]);
        return points;
    };

    const PORTRAIT = ['portrait', 1], TWO_COLUMN = ['landscape', 2], WIDE = ['landscape', 1];
    const same = (a, b) => a !== null && b !== null && a[0] === b[0] && a[1] === b[1];
    const choose = (content, frame, rules, sizes) => {
        const [forced, hasTable, wideOption] = rules;
        const floor = sizes[sizes.length - 1];
        const results = new Map();
        const measure = (option) => {
            const key = option.join('|');
            if (!results.has(key)) {
                const [cards, fits, widthFits] = cardsNeeded(content, frame, option[0], option[1], floor);
                results.set(key, [widthFits && fits, widthFits, cards]);
            }
            return results.get(key);
        };
        if (forced !== null && measure(forced)[0]) return [true, measure(forced)[2], forced[0], forced[1]];
        const options = [TWO_COLUMN, PORTRAIT].concat(wideOption || same(forced, WIDE) ? [WIDE] : []);
        for (const option of options) measure(option);
        if (hasTable && !options.some(option => results.get(option.join('|'))[0])) { options.push(WIDE); measure(WIDE); }
        let fitting = options.filter(option => results.get(option.join('|'))[0]);
        if (!fitting.length) return null;
        const fewest = Math.min(...fitting.map(option => results.get(option.join('|'))[2]));
        fitting = fitting.filter(option => results.get(option.join('|'))[2] === fewest);
        if (fitting.some(option => same(option, PORTRAIT)) && (fitting.length === 1 || fitsCards(content, frame, 'portrait', 1, env.portraitFont, fewest)))
            return [true, fewest, 'portrait', 1];
        if (fitting.length > 1) {
            const fonts = fitting.map(option => bestFont(content, frame, option[0], option[1], fewest, sizes) ?? floor);
            const largest = Math.max(...fonts);
            fitting = fitting.filter((_, i) => fonts[i] === largest);
        }
        return [true, fewest, fitting[0][0], fitting[0][1]];
    };

    const planItem = (item) => {
        const sizes = env.sizes, floor = sizes[sizes.length - 1];
        const content = new Content(item.blocks.map(b => b.k === 't' ? new TextBlock(b) : new TableBlock(b)));
        const frame = new Frame(item.frame);
        const choice = choose(content, frame, item.rules, sizes);
        if (choice === null) return null;
        const [fits, cards, layout, columns] = choice;
        if (cards === 1) return {fits, cards, layout, columns};
        const font = bestFont(content, frame, layout, columns, cards, sizes) ?? floor;
        const [atoms] = content.atoms(columnWidth(layout, columns), font);
        const points = splitPoints(atoms, frame.usable(layout, font, true), columns, cards);
        return {fits, cards, layout, columns, font, points};
    };
    return {planItems: (items) => { const out = items.map(planItem); hintedCache.clear(); return out; }};
}
