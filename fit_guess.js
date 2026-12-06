(model) => (card, sizes, describe = false) => {
    // The size a card is expected to settle on, read from its text alone: no layout, so asking costs next to nothing.
    // The fit script starts its search one size above it (card_engine). A wrong guess only costs the search a layout
    // or two: the search still finds the size by laying the card out.
    // model: fit_guess.json, fitted on the full library by tools/fit_guess_model.py, which asks with describe = true for
    // the model's terms at every size ([height terms, room terms]) and fits their weights to what the cards measure.
    //   Each block's lines: its words wrapped at the size, with Open Sans's own advances (bold words in the bold face),
    //   breaking at spaces and after hyphens. Tables: their cells wrapped in columns sized as CSS sizes automatic
    //   tables. Height: lines x line height, the margins between blocks, rows, and a constant; room: what the title,
    //   meta line and footer leave. The guess is the largest size whose height fits its room.
    const MIN = sizes[sizes.length - 1];
    const REG = model.regular, BLD = model.bold, AVG = model.average;
    const em = (text, table) => { let w = 0; for (let i = 0; i < text.length; i++) { const c = text.charCodeAt(i); w += c >= 32 && c < 256 ? table[c - 32] : AVG; } return w; };
    const pieces = (text, bold) => {
        // [width in em, starts a word]: a piece ends at a space or after a hyphen.
        const out = [];
        for (const word of text.split(' ')) {
            const table = bold.has(word) ? BLD : REG;
            let piece = '', first = true;
            for (const ch of word) {
                piece += ch;
                if (ch === '-' && piece.length > 1) { out.push([em(piece, table), first]); piece = ''; first = false; }
            }
            if (piece || first) out.push([em(piece, table), first]);
        }
        return out;
    };
    const lines = (parts, size, line) => {
        let count = 1, used = 0;
        const space = REG[0] * size;
        for (const [width, word] of parts) {
            let w = width * size, gap = word && used ? space : 0;
            if (used && used + gap + w > line + 1e-6) { count++; used = 0; gap = 0; }
            while (w > line) { count++; w -= line; }
            used += gap + w;
        }
        return count;
    };
    const text = (node) => (node ? node.textContent : '').replace(/\s+/g, ' ').trim();
    const inner = card.querySelector('.content-inner');
    if (!inner) return 0;
    // Text by block: inline tags join the block they are in, any other element starts one; tables apart.
    const INLINE = new Set(['SPAN', 'STRONG', 'B', 'EM', 'I', 'A', 'SUP', 'SUB', 'SMALL', 'CODE', 'BR', 'U', 'S', 'MARK']);
    const BULLET = /^[\s•◦▪▫–\-*·]{1,2}$/;
    const blocks = [], tables = [];
    const margins = (element) => {
        const m = /margin:\s*([\d.]+)(?:em)?\s+[\d.]+(?:em)?\s+([\d.]+)(?:em)?/.exec(element.getAttribute('style') || '');
        if (m) return [+m[1], +m[2]];
        return element.tagName === 'P' || element.classList.contains('card-nested') || element.classList.contains('card-list') ? [0, 0.4] : [0, 0];
    };
    const walk = (element, indent) => {
        let current = null;
        const flush = () => {
            // A bullet on its own beside a block (a flex row) shares that block's first line.
            if (current && current[0].trim() && !BULLET.test(current[0].trim())) {
                const [top, bottom] = margins(element);
                blocks.push({parts: pieces(current[0].replace(/\s+/g, ' ').trim(), new Set(current[1].split(' ').filter(Boolean))), indent, top, bottom});
            }
            current = null;
        };
        for (const child of element.childNodes) {
            if (child.nodeType === 3) { (current ??= ['', ''])[0] += child.data; continue; }
            if (child.nodeType !== 1) continue;
            if (child.tagName === 'TABLE' || child.classList.contains('card-table-block')) { flush(); tables.push(...(child.tagName === 'TABLE' ? [child] : child.querySelectorAll('table'))); continue; }
            if (INLINE.has(child.tagName)) {
                current ??= ['', ''];
                const t = child.textContent; current[0] += t;
                if (child.tagName === 'STRONG' || child.tagName === 'B') current[1] += ' ' + t.replace(/\s+/g, ' ');
                else for (const b of child.querySelectorAll('strong, b')) current[1] += ' ' + b.textContent.replace(/\s+/g, ' ');
                continue;
            }
            flush();
            const m = /margin:\s*[\d.]+(?:em)?\s+[\d.]+(?:em)?\s+[\d.]+(?:em)?\s+([\d.]+)em/.exec(child.getAttribute('style') || '');
            walk(child, indent + (m ? +m[1] : 0) + (child.tagName === 'UL' || child.tagName === 'OL' ? 1.2 : 0));
        }
        flush();
    };
    walk(inner, 0);
    let gaps = 0;
    blocks.forEach((b, n) => { gaps += n + 1 < blocks.length ? Math.max(b.bottom, blocks[n + 1].top) : b.bottom; });
    const cells = tables.map(t => [...t.rows].map(r => [...r.cells].map(c => { const s = text(c);
        return [pieces(s, new Set()), Math.max(0, ...s.split(' ').map(w => em(w, REG))), em(s, REG)]; })));
    const landscape = card.classList.contains('landscape');
    const columns = /column-count:\s*2/.test(inner.getAttribute('style') || '') ? 2 : 1;
    // The text's width (card_layout.content_width), the header's and the footer's (set in from it: card_layout.NEST).
    const full = landscape ? 310 : 218, width = columns === 2 ? (full - 12.5) / 2 : full, split = columns;
    const header = full - (landscape ? 16 : 10), base = full - (landscape ? 18 : 12);
    const titleText = text(card.querySelector('.title')).toUpperCase(), footerText = text(card.querySelector('.card-footer')), metaText = text(card.querySelector('.meta'));
    const title = pieces(titleText, new Set(titleText.split(' '))), footer = footerText ? pieces(footerText, new Set(footerText.split(' '))) : null;
    const meta = pieces(metaText, new Set(metaText.split(' ')));
    const need = model.need[landscape], rooms = model.room[landscape];
    const lh = (size) => 1.1 + (size - MIN) / (11.5 - MIN) * 0.25;
    const tableLines = (rows, size) => {
        const s = size * 0.9, cols = Math.max(0, ...rows.map(r => r.length)), low = new Array(cols).fill(0), high = new Array(cols).fill(0);
        for (const r of rows) r.forEach(([, longest, whole], k) => { low[k] = Math.max(low[k], longest * s + 9); high[k] = Math.max(high[k], whole * s + 9); });
        const sum = (a) => a.reduce((x, y) => x + y, 0);
        let widths;
        if (sum(high) <= width) widths = high.map(h => h + (width - sum(high)) * h / Math.max(sum(high), 1));
        else if (sum(low) >= width) widths = low;
        else { const spare = width - sum(low), extra = high.map((h, k) => h - low[k]); widths = low.map((l, k) => l + spare * extra[k] / Math.max(sum(extra), 1e-9)); }
        return rows.map(r => Math.max(1, ...r.map(([parts], k) => lines(parts, s, Math.max(8, widths[k] - 9)))));
    };
    const termsAt = (index) => {
        const size = sizes[index], pitch = size * lh(size);
        let textLines = 0;
        for (const b of blocks) textLines += lines(b.parts, size, Math.max(20, width - b.indent * size));
        let rowLines = 0, rowCount = 0;
        for (const t of cells) { const rows = tableLines(t, size); rowCount += rows.length; for (const n of rows) rowLines += n; }
        const terms = [textLines * pitch / split, gaps * size / split, rowLines * 0.9 * size * 1.1 / split, rowCount / split, cells.length, (blocks[0] ? blocks[0].top : 0) * size, 1];
        const titleSize = Math.max(size * 1.04, 7), small = Math.max(size * 0.7, 6.3);
        const roomTerms = [1, (lines(title, titleSize, header - Math.max(size * 2.9, 12) - Math.max(size, 2) - 30) - 1) * titleSize * (0.95 + (size - MIN) / (11.5 - MIN) * 0.15),
            footer ? lines(footer, small, base) * small * 1.15 : 0, footer ? 1 : 0, lines(meta, small, header) * small];
        return [terms, roomTerms];
    };
    if (describe) return {landscape, terms: sizes.map((_, index) => termsAt(index))};
    const fits = (index) => {
        const [terms, roomTerms] = termsAt(index);
        const height = terms.reduce((h, t, k) => h + t * need[k], 0);
        const room = roomTerms.reduce((r, t, k) => r + t * rooms[index][k], 0);
        return height <= room;
    };
    // The largest size expected to fit, by halving: the model's height only grows with the size.
    let low = -1, high = sizes.length - 1;
    while (high - low > 1) { const mid = (low + high) >> 1; if (fits(mid)) high = mid; else low = mid; }
    return high;
}
