"""The sampled waves (a point every half unit) redrawn as cubic Beziers.

The divider's crisscrossing waves, and the copies of the divider on the card backs, were written as polylines
of 161 points. Each becomes a path of cubic segments, one per quarter wave (16 samples), each segment the cubic
that matches the polyline's ends and slopes there (slopes from the neighbouring samples); a segment is halved
until no sample lies further than TOLERANCE from it. Everything else in each file stays byte for byte.

python curves.py ROOT OUT     # reads ROOT/icons, writes the redrawn files to OUT and reports sizes and fit error
"""
import math, os, re, sys

TOLERANCE = 0.01       # in the drawing's own units (the divider is 200 units across a 192 px card line)
SPAN = 16              # samples per segment to start with (a quarter wave)
FILES = ['ornamental-divider.svg', 'card-back.svg', 'card-back-2.svg', 'card-back-3.svg']
POLY = re.compile(r'<polyline points="([^"]*)"')


def f(v):
    return ('%.3f' % v).rstrip('0').rstrip('.') if abs(v) >= 0.0005 else '0'


def slope(points, i):
    a, b = points[max(i - 1, 0)], points[min(i + 1, len(points) - 1)]
    return (b[0] - a[0], b[1] - a[1])


def cubic(points, i, j):
    """The cubic from points[i] to points[j] with the samples' slopes at both ends (Hermite), as 4 points."""
    p0, p3 = points[i], points[j]
    t0, t3 = slope(points, i), slope(points, j)
    # Hermite tangents are per unit parameter: scale the sample-step slopes by the segment's step count.
    n = j - i
    k0 = n / (2 if 0 < i < len(points) - 1 else 1)
    k3 = n / (2 if 0 < j < len(points) - 1 else 1)
    return [p0, (p0[0] + t0[0] * k0 / 3, p0[1] + t0[1] * k0 / 3), (p3[0] - t3[0] * k3 / 3, p3[1] - t3[1] * k3 / 3), p3]


def at(c, t):
    u = 1 - t
    return tuple(u * u * u * c[0][k] + 3 * u * u * t * c[1][k] + 3 * u * t * t * c[2][k] + t * t * t * c[3][k] for k in (0, 1))


def distance(c, p):
    """Distance from p to the cubic (dense search)."""
    return min(math.dist(at(c, s / 200), p) for s in range(201))


def fit(points):
    segments, worst, i = [], 0.0, 0
    while i < len(points) - 1:
        j = min(i + SPAN, len(points) - 1)
        while True:
            c = cubic(points, i, j)
            error = max((distance(c, points[k]) for k in range(i + 1, j)), default=0.0)
            if error <= TOLERANCE or j - i <= 2:
                break
            j = i + (j - i) // 2
        segments.append(c); worst = max(worst, error); i = j
    return segments, worst


def wave(sign, x_in=94, x_out=14, amp=2.4, half=16, cy=5):
    """dividers.wave's curve, exactly: y(x) and dy/dx (x running from x_in down to x_out)."""
    def y(x):
        return cy + sign * amp * (x - x_out) / (x_in - x_out) * math.cos(math.pi * (x_in - x) / half)
    def dy(x):
        a, da = amp * (x - x_out) / (x_in - x_out), amp / (x_in - x_out)
        c, dc = math.cos(math.pi * (x_in - x) / half), math.sin(math.pi * (x_in - x) / half) * math.pi / half
        return sign * (da * c + a * dc)
    return y, dy


def exact(points):
    """The divider wave these samples were taken from, as one cubic per eighth of a wave, or None."""
    for sign in (1, -1):
        y, dy = wave(sign)
        if max(abs(y(px) - py) for px, py in points) > 0.006:
            continue
        # The longest even steps that stay within EXACT of the curve (the polyline itself strays up to 0.012
        # units between its samples, so this is closer to the drawn wave than the samples were).
        for count in (5, 8, 10, 16, 20, 40):
            xs = [94 - 80 * k / count for k in range(count + 1)]
            segments, worst = [], 0.0
            for a, b in zip(xs, xs[1:]):
                h = b - a
                c = [(a, y(a)), (a + h / 3, y(a) + dy(a) * h / 3), (b - h / 3, y(b) - dy(b) * h / 3), (b, y(b))]
                worst = max(worst, max(abs(at(c, s / 100)[1] - y(at(c, s / 100)[0])) for s in range(101)))
                segments.append(c)
            if worst <= EXACT:
                return segments, worst
    return None


EXACT = 0.004


def path_of(points_text):
    points = [tuple(map(float, p.split(','))) for p in points_text.split()]
    segments, worst = exact(points) or fit(points)
    # Relative steps between the rounded absolute points (so rounding never adds up along the wave); a
    # segment whose first control point mirrors the last one's second is written as "s".
    r = lambda v: round(v, 3)
    cur = (r(segments[0][0][0]), r(segments[0][0][1]))
    d, previous = f'M{f(cur[0])},{f(cur[1])}', None
    for c in segments:
        c1, c2, p = [(r(x), r(y)) for x, y in c[1:]]
        rel = lambda q: f'{f(q[0] - cur[0])},{f(q[1] - cur[1])}'
        if previous and abs(c1[0] - (2 * cur[0] - previous[0])) < 0.0015 and abs(c1[1] - (2 * cur[1] - previous[1])) < 0.0015:
            d += f's{rel(c2)} {rel(p)}'
        else:
            d += f'c{rel(c1)} {rel(c2)} {rel(p)}'
        previous, cur = c2, p
    return d, len(segments), worst


def redraw(svg):
    report = []
    def one(match):
        d, count, worst = path_of(match.group(1))
        report.append((count, worst))
        return f'<path d="{d}"'
    return POLY.sub(lambda m: one(m) if len(m.group(1).split()) > 24 else m.group(0), svg), report


def main():
    root, out = sys.argv[1], sys.argv[2]
    os.makedirs(out, exist_ok=True)
    for name in FILES:
        old = open(os.path.join(root, 'icons', name), encoding='utf-8', newline='').read()
        new, report = redraw(old)
        open(os.path.join(out, name), 'w', encoding='utf-8', newline='').write(new)
        print(f'{name}: {len(old)} -> {len(new)} bytes, {len(report)} waves, {sum(c for c, _ in report)} segments, '
              f'worst distance from a sample {max((w for _, w in report), default=0):.4f} units')


if __name__ == '__main__':
    main()
