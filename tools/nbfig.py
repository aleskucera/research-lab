"""Shared figure helper for the pages of a Lab. Every figure is an SVG written on one line (so that it can be inlined into
a Markdown page) and styled only through the nb-* classes of app/assets/app.css, which follow the light and
dark theme. Rules: guide/figures.md.

    from nbfig import Plot
    p = Plot(330, 250, x=(8000, 128000), y=(0, 0.04), xlog=True, label="training steps")
    p.grid(yticks=[0, 0.01, 0.02], xticks=[(8000, "8k"), (32000, "32k")])
    p.line(points, series=1); p.dots(points, series=1, values=True)
    p.save("fig/curve.svg")
"""
import math
import os


class Plot:
    def __init__(self, w, h, x, y, xlog=False, label="", ml=40, mr=12, mt=10, mb=34, title=""):
        self.w, self.h, self.x, self.y, self.xlog = w, h, x, y, xlog
        self.ml, self.mr, self.mt, self.mb = ml, mr, mt, mb
        self.o = [f'<svg viewBox="0 0 {w} {h}" role="img" aria-label="{title or label}">']
        if label:
            self.o.append(f'<text class="nb-label" x="{(ml + w - mr) / 2:.1f}" y="{h - 3}" text-anchor="middle">{label}</text>')

    def px(self, v):
        a, b = self.x
        t = (math.log(v) - math.log(a)) / (math.log(b) - math.log(a)) if self.xlog else (v - a) / (b - a)
        return self.ml + t * (self.w - self.ml - self.mr)

    def py(self, v):
        a, b = self.y
        return self.mt + (1 - (v - a) / (b - a)) * (self.h - self.mt - self.mb)

    def grid(self, yticks=(), xticks=(), yfmt="{:g}", vlines=False):
        for t in yticks:
            self.o.append(f'<line class="nb-grid" x1="{self.ml}" y1="{self.py(t):.1f}" x2="{self.w - self.mr}" y2="{self.py(t):.1f}"/>'
                          f'<text class="nb-tick" x="{self.ml - 5}" y="{self.py(t) + 3.5:.1f}" text-anchor="end">{yfmt.format(t)}</text>')
        for t in xticks:
            v, lab = t if isinstance(t, tuple) else (t, f"{t:g}")
            if vlines:
                self.o.append(f'<line class="nb-grid" x1="{self.px(v):.1f}" y1="{self.mt}" x2="{self.px(v):.1f}" y2="{self.py(self.y[0]):.1f}"/>')
            self.o.append(f'<text class="nb-tick" x="{self.px(v):.1f}" y="{self.py(self.y[0]) + 13:.1f}" text-anchor="middle">{lab}</text>')

    def hline(self, v, text="", above=False):
        self.o.append(f'<line class="nb-ref" x1="{self.ml}" y1="{self.py(v):.1f}" x2="{self.w - self.mr}" y2="{self.py(v):.1f}"/>')
        if text:
            self.o.append(f'<text class="nb-label" x="{self.w - self.mr + 4}" y="{self.py(v) + (-2 if above else 3.5):.1f}">{text}</text>')

    def vline(self, v, text=""):
        self.o.append(f'<line class="nb-ref" x1="{self.px(v):.1f}" y1="{self.mt}" x2="{self.px(v):.1f}" y2="{self.py(self.y[0]):.1f}"/>')
        if text:
            self.o.append(f'<text class="nb-label" x="{self.px(v):.1f}" y="{self.mt + 9}" text-anchor="middle">{text}</text>')

    def line(self, pts, series=1, thin=False):
        self.o.append(f'<path class="{"nb-thin" if thin else "nb-line"} nb-l{series}" d="M' + " L".join(f"{self.px(a):.1f} {self.py(b):.1f}" for a, b in pts) + '"/>')

    def dots(self, pts, series=1, r=4.5, values=False, fmt="{:.3f}", open_=False, tip=None, square=False):
        for i, (a, b) in enumerate(pts):
            t = f"<title>{tip[i]}</title>" if tip else ""
            cls = f"nb-open nb-l{series}" if open_ else f"nb-dot nb-f{series}"
            if square:
                self.o.append(f'<rect class="{cls}" x="{self.px(a) - r:.1f}" y="{self.py(b) - r:.1f}" width="{2 * r}" height="{2 * r}">{t}</rect>')
            else:
                self.o.append(f'<circle class="{cls}" cx="{self.px(a):.1f}" cy="{self.py(b):.1f}" r="{r}">{t}</circle>')
            if values:
                self.o.append(f'<text class="nb-value" x="{self.px(a):.1f}" y="{self.py(b) - r - 4:.1f}" text-anchor="middle">{fmt.format(b)}</text>')

    def text(self, x, y, s, anchor="start", cls="nb-label"):
        self.o.append(f'<text class="{cls}" x="{x:.1f}" y="{y:.1f}" text-anchor="{anchor}">{s}</text>')

    def raw(self, s):
        self.o.append(s)

    def save(self, path):
        os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
        open(path, "w").write("".join(self.o) + "</svg>\n")
