(fonts) => {
    // The PDF content of every sheet on the page, drawn as Chromium's print draws it, without printing (pdf_writer.py
    // makes the file). fonts: fonts/fontdata.json, {file: {name, upem, cmap: {code: gid}, widths: [advance], ligatures}}.
    // Returns {pages: [content stream], forms: {name: [content, group]}, states: {name: ExtGState entries},
    //          plates: {name: bitmap key}, unsupported: [reason]}. A form, state or plate is named after what it holds, so
    // every process and every call names it alike; each is returned once in the page's life. Font file n is /Fn.
    const D = 3.125, R2 = Math.SQRT1_2, RASTER = 300 / 72;
    const state = window.__pdfPage = window.__pdfPage || {bodies: new Map(), shells: new Map(), clips: new Map(), names: new Map(), sent: new Set()};
    const out = {pages: [], forms: {}, states: {}, plates: {}, unsupported: []};
    // A name for a definition: two 32-bit FNV-1a hashes of it (kept for the page's life, so each is hashed once).
    const nameOf = (prefix, text) => {
        let name = state.names.get(prefix + text);
        if (name !== undefined) return name;
        let a = 0x811c9dc5, b = 0x01000193 ^ 0x5bd1e995;
        for (let i = 0; i < text.length; i++) { const c = text.charCodeAt(i); a = Math.imul(a ^ c, 0x01000193); b = Math.imul(b ^ c, 0x5bd1e995) ^ (b >>> 15); }
        name = prefix + (a >>> 0).toString(16).padStart(8, '0') + (b >>> 0).toString(16).padStart(8, '0');
        state.names.set(prefix + text, name);
        return name;
    };
    const define = (table, name, value) => { if (!state.sent.has(name)) { state.sent.add(name); out[table][name] = value; } };
    // RASTER_BACKGROUNDS: class name -> its bitmap's key ('plate:<artwork>:<size>' for a bundled background).
    const rasterKeys = new Map(Object.entries((window.__rasterBackgrounds || {}).classes || {}).filter(([k]) => k.startsWith('card')).map(([k, name]) => [name, k.slice(4)]));
    const fontFiles = Object.keys(fonts);
    const range = document.createRange();

    // ---- numbers as Skia writes them (SkFloatToDecimal of the float32 value) ----
    const cache = new Map();
    const num = (value) => {
        let v = Math.fround(value);
        let text = cache.get(v);
        if (text !== undefined) return text;
        if (v === 0 || !isFinite(v)) text = '0';
        else {
            let sign = '';
            if (v < 0) { sign = '-'; v = -v; }
            let e = Math.floor(Math.log2(v)) + 1;
            while (v / 2 ** e >= 1) e++;
            while (v / 2 ** e < 0.5) e--;
            const decimalExponent = Math.floor(0.3010299956639812 * e);
            let shift = decimalExponent - 8;
            const power = 10 ** (-shift);
            let d = Math.trunc(v * power + 0.5);
            if (d > 167772159) { shift = decimalExponent - 7; d = Math.trunc(v * (power * 0.1) + 0.5); }
            while (d % 10 === 0) { d /= 10; shift++; }
            const digits = String(d);
            if (shift >= 0) text = sign + digits + '0'.repeat(shift);
            else {
                const point = digits.length + shift;
                text = point > 0 ? sign + digits.slice(0, point) + '.' + digits.slice(point) : sign + '.' + '0'.repeat(-point) + digits;
            }
        }
        cache.set(Math.fround(value), text);
        return text;
    };
    const comp = (v) => v === 0 || v === 1 ? String(v) : v.toFixed(4).replace(/0+$/, '').replace(/\.$/, '').replace(/^0\./, '.');
    const colors = new Map();
    const color = (css) => {
        let found = colors.get(css);
        if (found) return found;
        let m = /^rgba?\(([\d.]+), ([\d.]+), ([\d.]+)(?:, ([\d.]+))?\)$/.exec(css), rgb, alpha = 1;
        if (m) {
            rgb = [m[1], m[2], m[3]].map(v => comp(+v / 255)).join(' ');
            // rgba() keeps its alpha in 8 bits; Skia writes it to three decimals.
            if (m[4] !== undefined) alpha = Math.round(Math.round(+m[4] * 255) / 255 * 1000) / 1000;
        } else {
            m = /^color\(srgb ([\d.e-]+) ([\d.e-]+) ([\d.e-]+)(?: \/ ([\d.]+))?\)$/.exec(css);
            if (!m) { out.unsupported.push('colour ' + css); return ['0 0 0', 1]; }
            rgb = [m[1], m[2], m[3]].map(v => comp(+v)).join(' ');
            if (m[4] !== undefined) alpha = +m[4];
        }
        found = [rgb, alpha]; colors.set(css, found); return found;
    };
    const gstate = (entries) => {
        const key = entries.map(([k, v]) => '/' + k + ' ' + (typeof v === 'number' ? num(v) : v)).join(' ');
        const name = nameOf('G', key); define('states', name, key);
        return '/' + name + ' gs';
    };
    // A form XObject: a transparency group (an element with its own opacity), or plain shared drawing.
    // bbox: [x0, y0, x1, y1] the drawing stays within, in its own space. A viewer composites a transparency group in
    // a buffer of that size, so it is kept tight (a page-sized group per watermark line made pages 3x slower to show).
    const form = (body, group = true, bbox = null) => {
        const box = bbox ? bbox.map(v => Math.round(v * 64) / 64) : null;
        const name = nameOf('X', (group ? 'g' : 'p') + (box ? box.join(',') : '') + body); define('forms', name, [body, group, box]);
        return '/' + name + ' Do';
    };

    // ---- curves as Skia hands them to the PDF ----
    const quadCubic = (a, b, c) => [a[0] + 2 / 3 * (b[0] - a[0]), a[1] + 2 / 3 * (b[1] - a[1]), c[0] + 2 / 3 * (b[0] - c[0]), c[1] + 2 / 3 * (b[1] - c[1]), c[0], c[1]];
    const conicCubics = (p0, p1, p2, w, tol) => {
        const k = (w - 1) / (4 * (2 + w - 1));
        let error = Math.hypot(k * (p0[0] - 2 * p1[0] + p2[0]), k * (p0[1] - 2 * p1[1] + p2[1])), pow2 = 0;
        while (pow2 < 5 && error > tol) { error *= 0.25; pow2++; }
        let pieces = [[p0, p1, p2, w]];
        for (let i = 0; i < pow2; i++) {
            const next = [];
            for (const [a, b, c, ww] of pieces) {
                const s = 1 / (1 + ww);
                const b0 = [(a[0] + ww * b[0]) * s, (a[1] + ww * b[1]) * s], b1 = [(ww * b[0] + c[0]) * s, (ww * b[1] + c[1]) * s];
                const m = [(a[0] + 2 * ww * b[0] + c[0]) * s / 2, (a[1] + 2 * ww * b[1] + c[1]) * s / 2], nw = Math.sqrt((1 + ww) / 2);
                next.push([a, b0, m, nw], [m, b1, c, nw]);
            }
            pieces = next;
        }
        return pieces.map(([a, b, c]) => quadCubic(a, b, c));
    };
    const corner = (cx, cy, r, a0, n, ops) => {
        const step = Math.PI / 2 / n, start = a0 * Math.PI / 180, far = r / Math.cos(step / 2);
        for (let i = 0; i < n; i++) {
            const t0 = start + i * step, t1 = t0 + step;
            const p0 = [cx + r * Math.cos(t0), cy + r * Math.sin(t0)], p2 = [cx + r * Math.cos(t1), cy + r * Math.sin(t1)];
            const q = [cx + far * Math.cos((t0 + t1) / 2), cy + far * Math.sin((t0 + t1) / 2)];
            ops.push(quadCubic(p0, q, p2));
        }
    };
    const rrectSegments = (x, y, w, h, r, n) => {
        const segs = [['m', x, y + h - r], ['l', x, y + r]];
        const c = []; corner(x + r, y + r, r, 180, n, c); c.forEach(s => segs.push(['c', ...s]));
        segs.push(['l', x + w - r, y]); c.length = 0; corner(x + w - r, y + r, r, 270, n, c); c.forEach(s => segs.push(['c', ...s]));
        segs.push(['l', x + w, y + h - r]); c.length = 0; corner(x + w - r, y + h - r, r, 0, n, c); c.forEach(s => segs.push(['c', ...s]));
        segs.push(['l', x + r, y + h]); c.length = 0; corner(x + r, y + h - r, r, 90, n, c); c.forEach(s => segs.push(['c', ...s]));
        segs.push(['h']);
        return segs;
    };
    const emit = (segs, map) => segs.map(s => {
        if (s[0] === 'h') return 'h';
        const values = map ? [] : s.slice(1);
        if (map) for (let i = 1; i < s.length; i += 2) values.push(...map(s[i], s[i + 1]));
        return values.map(num).join(' ') + ' ' + s[0];
    }).join('\n');

    const bounds = (segs) => {
        let x0 = Infinity, y0 = Infinity, x1 = -Infinity, y1 = -Infinity;
        for (const seg of segs) for (let i = 1; i + 1 < seg.length; i += 2) {
            x0 = Math.min(x0, seg[i]); x1 = Math.max(x1, seg[i]); y0 = Math.min(y0, seg[i + 1]); y1 = Math.max(y1, seg[i + 1]);
        }
        return [x0, y0, x1, y1];
    };
    const transformBox = (m, [x0, y0, x1, y1]) => {
        const pts = [[x0, y0], [x1, y0], [x1, y1], [x0, y1]].map(([x, y]) => [m[0] * x + m[2] * y + m[4], m[1] * x + m[3] * y + m[5]]);
        return [Math.min(...pts.map(q => q[0])), Math.min(...pts.map(q => q[1])), Math.max(...pts.map(q => q[0])), Math.max(...pts.map(q => q[1]))];
    };

    // ---- inline SVG art ----
    const NUMBER = /[-+]?(?:\d+\.?\d*|\.\d+)(?:[eE][-+]?\d+)?/g;
    const oval = (cx, cy, rx, ry, tol) => {
        const pts = [[cx + rx, cy], [cx, cy + ry], [cx - rx, cy], [cx, cy - ry]], corners = [[cx + rx, cy + ry], [cx - rx, cy + ry], [cx - rx, cy - ry], [cx + rx, cy - ry]];
        const segs = [['m', ...pts[0]]];
        for (let i = 0; i < 4; i++) for (const c of conicCubics(pts[i], corners[i], pts[(i + 1) % 4], R2, tol)) segs.push(['c', ...c]);
        segs.push(['h']); return segs;
    };
    // An SVG arc as Skia's SkPath::arcTo makes it (Blink hands arcs to Skia whole): conics of at most a third of a
    // turn, which then reach the PDF as every other conic does. Float32 where Skia computes in floats.
    const F = Math.fround;
    const arcCubics = (start, end, rx, ry, angle, large, sweep, tol) => {
        if (!rx || !ry || (start[0] === end[0] && start[1] === end[1])) return null;
        rx = F(Math.abs(rx)); ry = F(Math.abs(ry));
        const a = angle * Math.PI / 180;
        const rot = (deg) => { const r = deg * Math.PI / 180; return [F(Math.cos(r)), F(Math.sin(r))]; };
        const [c1, s1] = rot(-angle);
        const mx = F((start[0] - end[0]) * 0.5), my = F((start[1] - end[1]) * 0.5);
        const tx = F(F(c1 * mx) - F(s1 * my)), ty = F(F(s1 * mx) + F(c1 * my));
        let scale = F(F(F(tx * tx) / F(rx * rx)) + F(F(ty * ty) / F(ry * ry)));
        if (scale > 1) { scale = F(Math.sqrt(scale)); rx = F(rx * scale); ry = F(ry * scale); }
        // pointTransform: scale(1/rx, 1/ry) after rotate(-angle)
        const sx = F(1 / rx), sy = F(1 / ry);
        const unit = (p) => [F(sx * F(F(c1 * p[0]) - F(s1 * p[1]))), F(sy * F(F(s1 * p[0]) + F(c1 * p[1])))];
        let u0 = unit(start), u1 = unit(end);
        let dx = F(u1[0] - u0[0]), dy = F(u1[1] - u0[1]);
        const d = F(F(dx * dx) + F(dy * dy));
        let factor = F(Math.sqrt(Math.max(F(F(1 / d) - 0.25), 0)));
        if (sweep === large) factor = -factor;      // (arcSweep == kCCW) != large, with sweep 1 = kCW
        dx = F(dx * factor); dy = F(dy * factor);
        const cx = F(F(F(u0[0] + u1[0]) * 0.5) - dy), cy = F(F(F(u0[1] + u1[1]) * 0.5) + dx);
        u0 = [F(u0[0] - cx), F(u0[1] - cy)]; u1 = [F(u1[0] - cx), F(u1[1] - cy)];
        const theta1 = F(Math.atan2(u0[1], u0[0])), theta2 = F(Math.atan2(u1[1], u1[0]));
        let arc = F(theta2 - theta1);
        if (arc < 0 && sweep) arc = F(arc + F(Math.PI * 2)); else if (arc > 0 && !sweep) arc = F(arc - F(Math.PI * 2));
        if (Math.abs(arc) < Math.PI / 1e6) return null;
        const [c2, s2] = rot(angle);
        // back: rotate(angle) after scale(rx, ry)
        const back = (p) => { const x = F(p[0] * rx), y = F(p[1] * ry); return [F(F(c2 * x) - F(s2 * y)), F(F(s2 * x) + F(c2 * y))]; };
        const segments = Math.ceil(Math.abs(F(arc / F(2 * Math.PI / 3))));
        const width = F(arc / segments), t = F(Math.tan(F(0.5 * width)));
        if (!isFinite(t)) return null;
        const w = F(Math.sqrt(F(0.5 + F(F(Math.cos(width)) * 0.5))));
        const isInt = (v) => v === Math.floor(v);
        const integers = Math.abs(F(Math.PI / 2 - Math.abs(width))) <= 1 / 4096 && isInt(rx) && isInt(ry) && isInt(end[0]) && isInt(end[1]);
        const snap = (v) => Math.abs(v) <= 1 / 4096 ? 0 : v;
        const out = []; let theta = theta1, from = start;
        for (let i = 0; i < segments; i++) {
            const endTheta = F(theta + width), sinE = F(snap(Math.sin(endTheta))), cosE = F(snap(Math.cos(endTheta)));
            const p1 = [F(cosE + cx), F(sinE + cy)], p0 = [F(p1[0] + F(t * sinE)), F(p1[1] - F(t * cosE))];
            let control = back(p0), to = back(p1);
            if (integers) { control = control.map(Math.round); to = to.map(Math.round); }
            if (i === segments - 1) to = [end[0], end[1]];     // setLastPt: the arc ends where it was asked to
            for (const cubic of conicCubics(from, control, to, w, tol)) out.push(['c', ...cubic]);
            from = to; theta = endTheta;
        }
        return out;
    };
    const pathSegments = (d, tol) => {
        const tokens = d.match(/[A-Za-z]|[-+]?(?:\d+\.?\d*|\.\d+)(?:[eE][-+]?\d+)?/g) || [];
        const segs = []; let i = 0, cmd = null, cur = [0, 0], start = [0, 0], last = null;
        const nums = (n) => { const v = tokens.slice(i, i + n).map(Number); i += n; return v; };
        while (i < tokens.length) {
            if (/[A-Za-z]/.test(tokens[i])) cmd = tokens[i++];
            const rel = cmd === cmd.toLowerCase(), C = cmd.toUpperCase(), ox = rel ? cur[0] : 0, oy = rel ? cur[1] : 0;
            if (C === 'M') { const [x, y] = nums(2); cur = start = [x + ox, y + oy]; segs.push(['m', ...cur]); cmd = rel ? 'l' : 'L'; last = null; }
            else if (C === 'L') { const [x, y] = nums(2); cur = [x + ox, y + oy]; segs.push(['l', ...cur]); last = null; }
            else if (C === 'H') { const [x] = nums(1); cur = [x + (rel ? cur[0] : 0), cur[1]]; segs.push(['l', ...cur]); last = null; }
            else if (C === 'V') { const [y] = nums(1); cur = [cur[0], y + (rel ? cur[1] : 0)]; segs.push(['l', ...cur]); last = null; }
            else if (C === 'C') { const [a, b, c, e, x, y] = nums(6); const c2 = [c + ox, e + oy], p = [x + ox, y + oy]; segs.push(['c', a + ox, b + oy, ...c2, ...p]); last = ['C', c2]; cur = p; }
            else if (C === 'S') { const [c, e, x, y] = nums(4); const c1 = last && last[0] === 'C' ? [2 * cur[0] - last[1][0], 2 * cur[1] - last[1][1]] : cur; const c2 = [c + ox, e + oy], p = [x + ox, y + oy]; segs.push(['c', ...c1, ...c2, ...p]); last = ['C', c2]; cur = p; }
            else if (C === 'Q') { const [a, b, x, y] = nums(4); const q = [a + ox, b + oy], p = [x + ox, y + oy]; segs.push(['c', ...quadCubic(cur, q, p)]); last = ['Q', q]; cur = p; }
            else if (C === 'T') { const [x, y] = nums(2); const q = last && last[0] === 'Q' ? [2 * cur[0] - last[1][0], 2 * cur[1] - last[1][1]] : cur; const p = [x + ox, y + oy]; segs.push(['c', ...quadCubic(cur, q, p)]); last = ['Q', q]; cur = p; }
            else if (C === 'A') { const [rx, ry, angle, large, sweep, x, y] = nums(7); const p = [x + ox, y + oy]; segs.push(...(arcCubics(cur, p, rx, ry, angle, !!large, !!sweep, tol) || [['l', ...p]])); cur = p; last = null; }
            else if (C === 'Z') { segs.push(['h']); cur = start; last = null; }
            else { out.unsupported.push('path command ' + cmd); break; }
        }
        return segs;
    };
    const parseTransform = (text) => {
        let m = [1, 0, 0, 1, 0, 0];
        const mul = (a, b) => [a[0] * b[0] + a[1] * b[2], a[0] * b[1] + a[1] * b[3], a[2] * b[0] + a[3] * b[2], a[2] * b[1] + a[3] * b[3], a[4] * b[0] + a[5] * b[2] + b[4], a[4] * b[1] + a[5] * b[3] + b[5]];
        for (const [, name, args] of (text || '').matchAll(/(\w+)\s*\(([^)]*)\)/g)) {
            const v = (args.match(NUMBER) || []).map(Number); let t;
            if (name === 'translate') t = [1, 0, 0, 1, v[0], v[1] || 0];
            else if (name === 'scale') t = [v[0], 0, 0, v[1] ?? v[0], 0, 0];
            else if (name === 'rotate') { const a = v[0] * Math.PI / 180, c = Math.cos(a), s = Math.sin(a); t = [c, s, -s, c, 0, 0]; if (v.length === 3) t = mul(mul([1, 0, 0, 1, -v[1], -v[2]], t), [1, 0, 0, 1, v[1], v[2]]); }
            else if (name === 'matrix') t = v;
            else { out.unsupported.push('transform ' + name); t = [1, 0, 0, 1, 0, 0]; }
            m = mul(t, m);
        }
        return m;
    };
    const CAPS = {butt: 0, round: 1, square: 2}, JOINS = {miter: 0, round: 1, bevel: 2};
    // fold: art drawn as one group with an opacity (the watermarks) is drawn without that group, and artBody.opacity is
    // the opacity the caller applies with its own: a viewer composites one group, not one within another (pdfium,
    // which Chrome and Android show PDFs with, takes as long for the nested pair as for a group per shape).
    const artBody = (svg, rgb, scale, fold = false) => {
        const body = [];
        const top = [...svg.children].filter(c => !['title', 'desc', 'defs'].includes(c.localName));
        const folded = fold && top.length === 1 && top[0].localName === 'g' && !top[0].getAttribute('transform') &&
            parseFloat(top[0].getAttribute('opacity') ?? 1) < 1 ? top[0] : null;
        artBody.opacity = folded ? parseFloat(folded.getAttribute('opacity')) : 1;
        const inherited = {fill: svg.getAttribute('fill') || 'black', stroke: svg.getAttribute('stroke') || 'none', 'stroke-width': svg.getAttribute('stroke-width') || '1',
            'stroke-linecap': svg.getAttribute('stroke-linecap') || 'butt', 'stroke-linejoin': svg.getAttribute('stroke-linejoin') || 'miter', 'fill-rule': 'nonzero'};
        // boxes: where each shape drawn lies, in node's space (for the bounds of a group around them).
        const walk = (node, style, matrixScale, ops, boxes) => {
            for (const child of node.children) {
                const tag = child.localName, s = {...style};
                for (const key in s) { const v = child.getAttribute(key); if (v !== null) s[key] = v; }
                const t = child.getAttribute('transform');
                const opacity = child === folded ? 1 : parseFloat(child.getAttribute('opacity') ?? 1);
                if (tag === 'g') {
                    const m = t ? parseTransform(t) : null, inner = [], within = [];
                    if (m) inner.push('q', m.map(num).join(' ') + ' cm');
                    walk(child, s, m ? matrixScale * Math.hypot(m[0], m[1]) : matrixScale, inner, within);
                    if (m) inner.push('Q');
                    if (within.length) {
                        let box = [Math.min(...within.map(b => b[0])), Math.min(...within.map(b => b[1])), Math.max(...within.map(b => b[2])), Math.max(...within.map(b => b[3]))];
                        if (m) box = transformBox(m, box);
                        boxes.push(box);
                        // A group's opacity applies to what it holds drawn together (the watermarks: their shapes are opaque
                        // within one group, which a viewer composites once rather than once a shape).
                        if (opacity < 1) { ops.push('q', gstate([['ca', opacity]]), form(inner.join('\n'), true, box), 'Q'); continue; }
                    }
                    ops.push(...inner);
                    continue;
                }
                if (tag === 'title' || tag === 'desc' || tag === 'defs') continue;
                const tol = 0.25 / (scale * matrixScale * RASTER), f = (k) => parseFloat(child.getAttribute(k) || 0);
                let segs;
                if (tag === 'circle') segs = oval(f('cx'), f('cy'), f('r'), f('r'), tol);
                else if (tag === 'ellipse') segs = oval(f('cx'), f('cy'), f('rx'), f('ry'), tol);
                else if (tag === 'path') segs = pathSegments(child.getAttribute('d') || '', tol);
                else if (tag === 'line') segs = [['m', f('x1'), f('y1')], ['l', f('x2'), f('y2')]];
                else if (tag === 'polygon' || tag === 'polyline') {
                    const v = (child.getAttribute('points') || '').match(NUMBER).map(Number);
                    segs = [['m', v[0], v[1]]]; for (let i = 2; i + 1 < v.length; i += 2) segs.push(['l', v[i], v[i + 1]]);
                    if (tag === 'polygon') segs.push(['h']);
                } else if (tag === 'rect' && !child.getAttribute('rx') && !child.getAttribute('ry')) {
                    const X = f('x'), Y = f('y'), W = f('width'), H = f('height');
                    segs = [['m', X, Y], ['l', X + W, Y], ['l', X + W, Y + H], ['l', X, Y + H], ['h']];
                } else { out.unsupported.push('svg ' + tag); continue; }
                const part = [];
                if (t) part.push('q', parseTransform(t).map(num).join(' ') + ' cm');
                const path = emit(segs);
                if (s.fill !== 'none') part.push(rgb + ' RG ' + rgb + ' rg', gstate([['ca', 1]]), path, s['fill-rule'] === 'evenodd' ? 'f*' : 'f');
                if (s.stroke !== 'none' && parseFloat(s['stroke-width']) > 0)
                    part.push(rgb + ' RG ' + rgb + ' rg', gstate([['CA', 1], ['LC', CAPS[s['stroke-linecap']]], ['LJ', JOINS[s['stroke-linejoin']]], ['LW', parseFloat(s['stroke-width'])], ['ML', 4], ['ca', 1]]), path, 'S');
                if (t) part.push('Q');
                const width = s.stroke !== 'none' ? parseFloat(s['stroke-width']) || 0 : 0, margin = width * 2 + 1;
                let [x0, y0, x1, y1] = bounds(segs);
                let box = [x0 - margin, y0 - margin, x1 + margin, y1 + margin];
                if (t) box = transformBox(parseTransform(t), box);
                boxes.push(box);
                if (opacity < 1) ops.push('q', gstate([['ca', opacity]]), form(part.join('\n'), true, box), 'Q');
                else ops.push(...part);
            }
        };
        walk(svg, inherited, 1, body, []);
        return body.join('\n');
    };
    // An <svg> laid out at box (in the card's own space), its viewport clipped, its art at the device matrix.
    // fold (see artBody): drawArt.opacity is then the opacity the caller has to apply.
    function drawArt(svg, box, rgb, M, clipBox = box, fold = false) {
        const [x, y, w, h] = box;
        const vb = (svg.getAttribute('viewBox') || `0 0 ${w} ${h}`).match(NUMBER).map(Number);
        const scale = Math.min(w / vb[2], h / vb[3]);
        const tx = x + (w - vb[2] * scale) / 2 - vb[0] * scale, ty = y + (h - vb[3] * scale) / 2 - vb[1] * scale;
        const dev = (X, Y) => [M[0] * X + M[2] * Y + M[4], M[1] * X + M[3] * Y + M[5]];
        const [kx, ky, kw, kh] = clipBox;
        const c = [dev(kx, ky), dev(kx + kw, ky), dev(kx + kw, ky + kh), dev(kx, ky + kh)];
        const clip = M[1] === 0 && M[2] === 0 ? `${num(c[0][0])} ${num(c[0][1])} ${num(c[2][0] - c[0][0])} ${num(c[2][1] - c[0][1])} re`
            : `${num(c[0][0])} ${num(c[0][1])} m\n${c.slice(1).map(p => num(p[0]) + ' ' + num(p[1]) + ' l').join('\n')}\nh`;
        const full = [scale * M[0], scale * M[1], scale * M[2], scale * M[3], tx * M[0] + ty * M[2] + M[4], tx * M[1] + ty * M[3] + M[5]];
        const deviceScale = Math.hypot(M[0], M[1]) * scale, key = svg.outerHTML + '|' + rgb + '|' + deviceScale + (fold ? '|fold' : '');
        // The art's own drawing does not depend on where it stands: one shared form, placed by the same matrix.
        let found = state.bodies.get(key);
        if (found === undefined) {
            const drawing = artBody(svg, rgb, deviceScale, fold);
            found = [form(drawing, false, [vb[0] - vb[2], vb[1] - vb[3], vb[0] + 2 * vb[2], vb[1] + 2 * vb[3]]), artBody.opacity];
            state.bodies.set(key, found);
        }
        const [body, opacity] = found;
        drawArt.opacity = opacity;
        const xs = c.map(q => q[0]), ys = c.map(q => q[1]);
        drawArt.bounds = [Math.min(...xs) - 1, Math.min(...ys) - 1, Math.max(...xs) + 1, Math.max(...ys) + 1];
        return `q\n${clip}\nW n\nq\n${full.map(num).join(' ')} cm\n${body}\nQ\nQ`;
    }

    // ---- text ----
    const fileFor = (style) => 'OpenSans-' + (style.fontStyle === 'italic' ? 'italic' : 'normal') + '-' + (parseInt(style.fontWeight) >= 600 ? '700' : '400') + '.ttf';
    const FALLBACK = 'NotoSansSymbols2-suits.ttf';
    const hex = (gid) => gid.toString(16).toUpperCase().padStart(4, '0');
    const writeRun = (ops, file, size, x, baseline, text) => {
        const tm = `1 0 0 -1 ${num(x)} ${num(baseline)} Tm`;
        let offset = 0, i = 0;
        const fallback = fonts[FALLBACK];
        while (i < text.length) {
            // A stretch in one font: Open Sans where it has the character, the bundled symbol font where only it does.
            const primary = fonts[file];
            const inPrimary = (ch) => primary.cmap[ch.codePointAt(0)] !== undefined || !fallback || fallback.cmap[ch.codePointAt(0)] === undefined;
            const which = inPrimary(text[i]) ? file : FALLBACK, font = fonts[which];
            let j = i; while (j < text.length && (inPrimary(text[j]) ? file : FALLBACK) === which) j++;
            const piece = text.slice(i, j); i = j;
            const fontName = '/F' + fontFiles.indexOf(which);
            ops.push('BT');
            let place = [`${fontName} ${num(size)} Tf`, tm].concat(offset ? [`${num(offset)} 0 Td`] : []), plain = '';
            for (let k = 0; k < piece.length;) {
                let gid, source;
                if (piece[k] === 'f') for (const n of [3, 2]) { const p = piece.slice(k, k + n); if (p.length === n && font.ligatures[p] !== undefined) { gid = font.ligatures[p]; source = p; break; } }
                if (gid === undefined) { source = piece[k]; gid = font.cmap[source.codePointAt(0)] ?? 0; }
                k += source.length;
                offset += font.widths[gid] * size / font.upem;
                if (source.length === 1) { plain += hex(gid); continue; }
                if (plain) { ops.push(...place, `<${plain}> Tj`); plain = ''; place = []; }
                ops.push(`/Span<</ActualText (${source}) >> BDC`, ...place, `<${hex(gid)}> Tj`, 'EMC'); place = [];
            }
            if (plain) ops.push(...place, `<${plain}> Tj`);
            ops.push('ET');
        }
    };
    const visible = (c) => c !== ' ' && c !== '\n' && c !== '\t' && c !== '\r';

    // ---- tables ----
    const side = (style, name) => {
        const width = parseFloat(style['border' + name + 'Width']), st = style['border' + name + 'Style'];
        if (st === 'none' || st === 'hidden' || !width) return null;
        if (width !== 1 || st !== 'solid') { out.unsupported.push('border ' + width + ' ' + st); return null; }
        return style['border' + name + 'Color'];
    };

    // ---- the sheets ----
    for (const page of document.querySelectorAll('.page')) {
        // Only cards are drawn: anything else on a sheet (a card back, say) leaves the sheet to Chromium's print.
        for (const other of page.querySelectorAll(':scope > :not(.card-slot), .card-slot > :not(.card)'))
            out.unsupported.push('sheet holds ' + (other.className || other.tagName.toLowerCase()));
        const origin = page.getBoundingClientRect();
        const ops = ['.23999999 0 0 -.23999999 0 792 cm', 'q', '3.125 0 0 3.125 0 0 cm', '1 1 1 RG 1 1 1 rg', '0 0 816 1056 re', 'f', 'Q'];
        for (const card of page.querySelectorAll('.card:not(.stripe-copy)')) {
            const cs = getComputedStyle(card), landscape = card.classList.contains('landscape');
            const visual = card.getBoundingClientRect();
            const cx = (visual.left + visual.right) / 2 - origin.left, cy = (visual.top + visual.bottom) / 2 - origin.top;
            // A turned card is measured as it stands; its own (upright) geometry follows exactly from a quarter turn.
            const local = landscape
                ? (r) => [cx + cy - (r.top - origin.top) - r.height, (r.left - origin.left) - cx + cy, r.height, r.width]
                : (r) => [r.left - origin.left, r.top - origin.top, r.width, r.height];
            const [x, y, w, h] = local(visual);
            const ox = landscape ? x : 0, oy = landscape ? y : 0;
            const M = landscape ? [0, -D, D, 0, D * (cx + y - cy), D * (cy + cx - x)] : [D, 0, 0, D, 0, 0];
            const cm = M.map(num).join(' ') + ' cm';
            const dev = (X, Y) => [M[0] * (X - ox) + M[2] * (Y - oy) + M[4], M[1] * (X - ox) + M[3] * (Y - oy) + M[5]];
            // A card split between rarities (--stripe-colours: a merged family) is drawn once per rarity, each time from a copy
            // of the card in that rarity's colour (the deck's script made them, .stripe-copy, stacked on it) and clipped to that
            // colour's diagonal band: a band is where x/w + y/h falls in its share of 0..2, first at the top left, so the middle
            // band runs from corner to corner. Everything in the rarity's colour follows the bands; its text is written once.
            const stripes = cs.getPropertyValue('--stripe-colours').split('|').map(c => c.trim()).filter(Boolean);
            const copies = [...card.parentElement.querySelectorAll(':scope > .card.stripe-copy')];
            const layers = stripes.length > 1 && copies.length === stripes.length - 1 ? [card, ...copies] : [card];
            const bandClip = (i, map) => {
                // A layer's band, reaching 1 px back over the band before it (as on screen: no seam, nothing painted twice).
                const n = layers.length, x0 = map ? x : x - ox, y0 = map ? y : y - oy, s = i === 0 ? 0 : 1;
                const a = i === 0 ? -1 : 2 * i / n, z = i === n - 1 ? 3 : 2 * (i + 1) / n;
                return emit([['m', x0 + a * w - s, y0], ['l', x0 + z * w, y0], ['l', x0 + (z - 1) * w, y0 + h], ['l', x0 + (a - 1) * w - s, y0 + h], ['h']], map) + '\nW n';
            };
            const drawBody = (card, cs) => {
            const b = parseFloat(cs.borderTopWidth), r = parseFloat(cs.borderTopLeftRadius);
            const [fill] = color(cs.backgroundColor), [stroke] = color(cs.borderTopColor);
            // The card's outline, filled and stroked: one shared drawing for each place and colouring a card has.
            const shellKey = [x - ox, y - oy, w, h, b, r, fill, stroke].join(',');
            let shell = state.shells.get(shellKey);
            if (shell === undefined) {
                const path = emit(rrectSegments(x - ox + b / 2, y - oy + b / 2, w - b, h - b, r - b / 2, 8));
                shell = form([fill + ' RG ' + fill + ' rg', gstate([['ca', 1]]), path, 'f', stroke + ' RG ' + stroke + ' rg',
                    gstate([['CA', 1], ['LC', 0], ['LJ', 0], ['LW', b], ['ML', 4], ['ca', 1]]), path, 'S'].join('\n'), false,
                    [x - ox - 1, y - oy - 1, x - ox + w + 1, y - oy + h + 1]);
                state.shells.set(shellKey, shell);
            }
            ops.push('q', cm, shell, 'Q');
            // The background: the pre-made bitmap RASTER_BACKGROUNDS gave the card (its class names it), drawn in the padding box.
            const raster = [...card.classList].find(name => name.startsWith('raster-background-'));
            if (raster) {
                const key = rasterKeys.get(raster);
                if (!key || !key.startsWith('plate:')) out.unsupported.push('background ' + (key || raster));
                const plateName = nameOf('P', key || raster); define('plates', plateName, key);
                const cl = card.clientLeft, ct = card.clientTop, cw = card.clientWidth, ch = card.clientHeight;
                const ix = x + cl - ox, iy = y + ct - oy;
                const I = [cw * M[0], cw * M[1], -ch * M[2], -ch * M[3], ix * M[0] + (iy + ch) * M[2] + M[4], ix * M[1] + (iy + ch) * M[3] + M[5]];
                const clipKey = [x, y, cl, ct, cw, ch, r - b, ...M].join(',');
                let clip = state.clips.get(clipKey);
                if (clip === undefined) { clip = emit(rrectSegments(x + cl, y + ct, cw, ch, r - b, 2), dev); state.clips.set(clipKey, clip); }
                ops.push('q', clip, 'W n', 'q', I.map(num).join(' ') + ' cm', '0 0 0 RG 0 0 0 rg', gstate([['ca', 1]]), '/' + plateName + ' Do', 'Q', 'Q');
            } else {
                const own = cs.getPropertyValue('--bg-uri').trim();
                if (own && own !== "url('')" && own !== 'none') out.unsupported.push('background not made a bitmap');
            }
            // A watermark or emblem that is not plain shapes (a bitmap, a gradient) is a CSS mask, which is not drawn here.
            const mask = cs.getPropertyValue('--watermark-uri').trim();
            if (mask && mask !== "url('')" && mask !== 'none' && !card.classList.contains('drawn-watermark')) out.unsupported.push('watermark not drawn');
            const arts = [...card.querySelectorAll('svg')];
            for (const svg of arts) {
                if (!svg.classList.contains('watermark')) continue;
                const s = getComputedStyle(svg), [ax, ay, aw, ah] = local(svg.getBoundingClientRect());
                const body = drawArt(svg, [ax - ox, ay - oy, aw, ah], color(s.color)[0], M, undefined, true), opacity = parseFloat(s.opacity) * drawArt.opacity;
                if (opacity < 1) ops.push('q', gstate([['ca', opacity]]), form(body, true, drawArt.bounds), 'Q'); else ops.push(body);
            }
            const fills = [];
            for (const element of card.querySelectorAll('tr, td, th')) {
                const s = getComputedStyle(element);
                if (s.backgroundColor === 'rgba(0, 0, 0, 0)') continue;
                const [rgb, alpha] = color(s.backgroundColor), [L, T, W, H] = local(element.getBoundingClientRect());
                const l = Math.floor(L + 0.5), t = Math.floor(T + 0.5), rr = Math.floor(L + W + 0.5), bb = Math.floor(T + H + 0.5);
                fills.push(rgb + ' RG ' + rgb + ' rg', gstate([['ca', alpha]]), `${num(l - ox)} ${num(t - oy)} ${num(rr - l)} ${num(bb - t)} re`, 'f');
            }
            for (const table of card.querySelectorAll('table')) {
                const rows = [...table.rows].map(row => [...row.cells]);
                if (!rows.length) continue;
                const styles = rows.map(row => row.map(cell => getComputedStyle(cell)));
                const sides = styles.map(row => row.map(s => ['Top', 'Right', 'Bottom', 'Left'].map(n => side(s, n))));
                if (!sides.some(row => row.some(cell => cell.some(Boolean)))) continue;
                if (getComputedStyle(table).borderCollapse !== 'collapse') { out.unsupported.push('separate borders'); continue; }
                if (rows.some(row => row.some(cell => cell.colSpan !== 1 || cell.rowSpan !== 1)) || rows.some(row => row.length !== rows[0].length)) { out.unsupported.push('spanning cells'); continue; }
                const boxes = rows.map(row => row.map(cell => local(cell.getBoundingClientRect())));
                const X = boxes[0].map(bx => Math.floor(bx[0])).concat([Math.floor(boxes[0].at(-1)[0] + boxes[0].at(-1)[2])]);
                const T = boxes.map(row => Math.floor(row[0][1])).concat([Math.floor(boxes.at(-1)[0][1] + boxes.at(-1)[0][3])]);
                let current = null;
                const paint = (css, bx, by, bw, bh) => {
                    if (css !== current) { const [rgb] = color(css); fills.push(rgb + ' RG ' + rgb + ' rg', gstate([['ca', 1]])); current = css; }
                    fills.push(`${num(bx - ox)} ${num(by - oy)} ${num(bw)} ${num(bh)} re`, 'f');
                };
                const horizontal = (css, line, k) => { if (css) { const from = k === 0 ? X[k] : X[k] + 1; paint(css, from, T[line], X[k + 1] + 1 - from, 1); } };
                for (let ri = 0; ri < rows.length; ri++) {
                    const y0 = ri === 0 ? T[ri] : T[ri] + 1, y1 = T[ri + 1] + 1, here = sides[ri], above = ri ? sides[ri - 1] : null, below = sides[ri + 1];
                    // The edge above: this row's top, unless the row above won it with a different border.
                    const tops = here.map((cell, k) => { const theirs = above ? above[k][2] : null; return !above || theirs === null || theirs === cell[0] ? cell[0] : null; });
                    for (let k = 0; k < here.length; k++) {
                        const left = k ? (here[k - 1][1] ?? here[k][3]) : here[k][3];
                        if (left) paint(left, X[k], y0, 1, y1 - y0);
                        horizontal(tops[k], ri, k);
                    }
                    const right = here.at(-1)[1];
                    if (right) paint(right, X.at(-1), y0, 1, y1 - y0);
                    for (let k = 0; k < here.length; k++) {
                        const mine = here[k][2];
                        if (!below) horizontal(mine, ri + 1, k);
                        else { const theirs = below[k][0]; if (mine !== null && (theirs === null || theirs !== mine)) horizontal(mine, ri + 1, k); }
                    }
                }
            }
            if (fills.length) ops.push('q', cm, ...fills, 'Q');
            for (const svg of arts) {
                if (svg.classList.contains('watermark')) continue;
                // An <svg> in the flow is painted at its position snapped to whole pixels, at its own size.
                const s = getComputedStyle(svg), [ax, ay, aw, ah] = local(svg.getBoundingClientRect());
                // Its viewport is clipped to its box snapped to whole pixels.
                const snap = (v) => Math.floor(v + 0.5), left = snap(ax), top = snap(ay);
                ops.push(drawArt(svg, [left - ox, top - oy, aw, ah], color(s.color)[0], M, [left - ox, top - oy, snap(ax + aw) - left, snap(ay + ah) - top]));
            }
            };
            // The card whole; each copy from 1 px before its band to the far corner, over it (its background hides all beneath,
            // so nothing shows twice and no band edge is left without a layer under it), as on screen.
            const onward = (i) => { const a = 2 * i / layers.length;
                return emit([['m', x + a * w - 1, y], ['l', x + 3 * w, y], ['l', x + 2 * w, y + h], ['l', x + (a - 1) * w - 1, y + h], ['h']], dev) + '\nW n'; };
            for (let li = 0; li < layers.length; li++) {
                if (li) ops.push('q', onward(li));
                drawBody(layers[li], li ? getComputedStyle(layers[li]) : cs);
                if (li) ops.push('Q');
            }
            // Each text node's colour in every layer (the same node, in order, in each copy).
            const textNodes = (root) => { const list = [], walker = document.createTreeWalker(root, NodeFilter.SHOW_TEXT); for (let n = walker.nextNode(); n; n = walker.nextNode()) if (!n.parentElement.closest('svg')) list.push(n); return list; };
            const layerNodes = layers.map(textNodes);
            let nodeIndex = -1;
            const text = ['q', cm];
            const walker = document.createTreeWalker(card, NodeFilter.SHOW_TEXT);
            for (let node = walker.nextNode(); node; node = walker.nextNode()) {
                const parent = node.parentElement;
                if (parent.closest('svg')) continue;
                nodeIndex++;
                range.selectNodeContents(node);
                const rects = [...range.getClientRects()].filter(q => q.width > 0 && q.height > 0).map(local);
                if (!rects.length) continue;
                const s = getComputedStyle(parent), data = node.data, size = parseFloat(s.fontSize), file = fileFor(s);
                if (!/Open Sans/.test(s.fontFamily)) out.unsupported.push('font ' + s.fontFamily);
                const charBox = (i) => { range.setStart(node, i); range.setEnd(node, i + 1); const q = range.getClientRects()[0]; return q && local(q); };
                // Where each line of the node starts: the first character not on the line before (a line may go on in the next column).
                // Searched from a guess (the line before's length; for the second line, its share of the width), widening
                // until the start is bracketed, then halving: about two character boxes a line instead of a search of the rest.
                const starts = [0], widths = rects.reduce((sum, q) => sum + q[2], 0);
                for (let line = 1; line < rects.length; line++) {
                    const prev = rects[line - 1], low0 = starts[line - 1], n = data.length;
                    if (low0 >= n) { starts.push(n); continue; }
                    const onPrev = (q) => q && Math.abs(q[1] - prev[1]) < 0.01 && q[0] >= prev[0] - 0.01 && q[0] < prev[0] + prev[2] + 0.01;
                    const off = (i) => !onPrev(charBox(i));
                    const span = line > 1 ? low0 - starts[line - 2] : Math.round(n * prev[2] / Math.max(widths, 1e-6));
                    const guess = Math.min(Math.max(low0 + span, low0), n - 1);
                    // The start is in (lo, hi]: lo is low0 - 1 or a character on the line before, hi is n or a character past it.
                    let lo, hi;
                    if (off(guess)) {
                        hi = guess; let step = 1; lo = hi - step;
                        while (lo >= low0 && off(lo)) { hi = lo; step *= 2; lo = hi - step; }
                        if (lo < low0) lo = low0 - 1;
                    } else {
                        lo = guess; let step = 1; hi = lo + step;
                        while (hi < n && !off(hi)) { lo = hi; step *= 2; hi = lo + step; }
                        if (hi > n) hi = n;
                    }
                    while (hi - lo > 1) { const mid = (lo + hi) >> 1; if (off(mid)) hi = mid; else lo = mid; }
                    starts.push(hi);
                }
                const runs = [];
                for (let line = 0; line < rects.length; line++) {
                    let a = starts[line]; const end = line + 1 < rects.length ? starts[line + 1] : data.length;
                    // A run starts where its line fragment does: at a space the line keeps, or at the first letter.
                    if (!visible(data[a])) { const q = charBox(a); if (!q || !q[2] || q[1] < rects[line][1] - 0.01) while (a < end && !visible(data[a])) a++; }
                    if (a >= end) continue;
                    let piece = data.slice(a, end).replace(/[\n\r\t ]+/g, ' ');
                    if (line + 1 < rects.length) piece = piece.replace(/ $/, '');
                    if (s.textTransform === 'uppercase') piece = piece.toUpperCase();
                    const baseline = Math.floor(rects[line][1] + Math.round(size * 2189 / 2048) + 0.5);
                    writeRun(runs, file, size, rects[line][0] - ox, baseline - oy, piece);
                }
                // A striped card's title: its letters once, as a clip (text render mode 7: the text stays in the PDF once,
                // searchable), each band's colour filled through them. One text object, so the clip is all of the letters.
                const colours = layers.length > 1 ? layerNodes.map(list => color(getComputedStyle((list[nodeIndex] || node).parentElement).color)[0]) : [color(s.color)[0]];
                if (colours.some(c => c !== colours[0])) {
                    // Coloured differently in different bands: the letters once, as a clip (text render mode 7: the text is in
                    // the PDF once, searchable), each band's colour filled through them. One text object, so the clip is all of them.
                    text.push('q', 'BT', '7 Tr', ...runs.filter(op => op !== 'BT' && op !== 'ET'), 'ET');
                    colours.forEach((rgb, i) => text.push('q', bandClip(i), rgb + ' rg', `${num(x - ox)} ${num(y - oy)} ${num(w)} ${num(h)} re`, 'f', 'Q'));
                    text.push('Q');
                } else text.push(colours[0] + ' RG ' + colours[0] + ' rg', ...runs);
            }
            ops.push(...text, 'Q');
        }
        out.pages.push(ops.join('\n'));
    }
    return out;
}
