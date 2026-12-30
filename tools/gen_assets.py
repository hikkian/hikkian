"""Draws all GitHub profile SVGs (dark & light) and optionally README.md from content.toml.

Text is rendered as vector outlines via fontTools + uharfbuzz so GitHub renders the exact
same typography on every OS/browser.

Usage:
    pip install fonttools uharfbuzz
    python tools/gen_assets.py content.toml dist
    python tools/gen_assets.py content.toml dist --readme README.md
"""
import argparse
import base64
import html
import io
import tomllib
import urllib.parse
import urllib.request
from pathlib import Path

import uharfbuzz as hb
from fontTools.pens.svgPathPen import SVGPathPen
from fontTools.pens.transformPen import TransformPen
from fontTools.ttLib import TTFont

FONT_URLS = {
    "inter-500.woff": "https://fonts.gstatic.com/s/inter/v20/UcCO3FwrK3iLTeHuS_nVMrMxCp50SjIw2boKoduKmMEVuI6fAZ9hjg.woff",
    "inter-600.woff": "https://fonts.gstatic.com/s/inter/v20/UcCO3FwrK3iLTeHuS_nVMrMxCp50SjIw2boKoduKmMEVuGKYAZ9hjg.woff",
    "inter-800.woff": "https://fonts.gstatic.com/s/inter/v20/UcCO3FwrK3iLTeHuS_nVMrMxCp50SjIw2boKoduKmMEVuDyYAZ9hjg.woff",
    "jbm-500.woff": "https://fonts.gstatic.com/s/jetbrainsmono/v24/tDbY2o-flEEny0FZhsfKu5WU4zr3E_BX0PnT8RD8-qxTOlOT.woff",
    "jbm-700.woff": "https://fonts.gstatic.com/s/jetbrainsmono/v24/tDbY2o-flEEny0FZhsfKu5WU4zr3E_BX0PnT8RD8L6tTOlOT.woff",
}

# Obsidian + Warm Titanium + Antique Gold (dark) / Warm Ivory + Bronze (light)
THEMES = {
    "dark": dict(
        bg0="#0B0C0E",
        bg1="#131417",
        card="#131519",
        card_feat0="#1B1813",
        card_feat1="#121418",
        border="#27292E",
        border_feat="#7E6440",
        ink="#F4F1EA",
        sub="#B4B1A9",
        muted="#807E78",
        accent="#D8AC6E",
        accent_soft="#3A2F20",
        gold="#C9A875",
        line="#2B2D33",
        node="#3F424A",
        logo_bg="#1B1D22",
        logo_fg="#F4F1EA",
        grid="#222429",
        pill="#1A1C21",
        pill_border="#2E3138",
        status_bg="#211C14",
    ),
    "light": dict(
        bg0="#F6F3EC",
        bg1="#EDE8DD",
        card="#FAF8F3",
        card_feat0="#F5EFE3",
        card_feat1="#FAF8F3",
        border="#DDD6C7",
        border_feat="#9B753D",
        ink="#141518",
        sub="#4D4B45",
        muted="#77746C",
        accent="#8C632B",
        accent_soft="#E9DEC8",
        gold="#A67E43",
        line="#CFC8B8",
        node="#BFB8A8",
        logo_bg="#18191D",
        logo_fg="#F6F3EC",
        grid="#E3DCCD",
        pill="#EFECE3",
        pill_border="#D8D1C2",
        status_bg="#F1E7D4",
    ),
}

SEALS = Path(__file__).resolve().parent
WARNINGS = []


def fonts_dir() -> Path:
    d = Path.home() / ".cache" / "profile-fonts"
    d.mkdir(parents=True, exist_ok=True)
    for name, url in FONT_URLS.items():
        if not (d / name).exists():
            (d / name).write_bytes(urllib.request.urlopen(url, timeout=30).read())
    return d


class Face:
    def __init__(self, path: Path):
        self.tt = TTFont(path)
        self.upem = self.tt["head"].unitsPerEm
        self.gs = self.tt.getGlyphSet()
        self.order = self.tt.getGlyphOrder()
        self.cmap = self.tt.getBestCmap()
        raw = TTFont(path)
        raw.flavor = None
        buf = io.BytesIO()
        raw.save(buf)
        self.hbfont = hb.Font(hb.Face(hb.Blob(buf.getvalue())))

    def shape(self, text):
        buf = hb.Buffer()
        buf.add_str(text)
        buf.guess_segment_properties()
        hb.shape(self.hbfont, buf, {"kern": True, "liga": True})
        return buf.glyph_infos, buf.glyph_positions

    def width(self, text, size):
        if not text:
            return 0.0
        _, pos = self.shape(text)
        return sum(p.x_advance for p in pos) * size / self.upem

    def path(self, text, x, y, size, fill, anchor="start"):
        missing = sorted({ch for ch in text if ord(ch) not in self.cmap and not ch.isspace()})
        if missing:
            WARNINGS.append(f"missing glyph {''.join(missing)!r} in {text!r}")
        infos, pos = self.shape(text)
        s = size / self.upem
        w = self.width(text, size)
        if anchor == "middle":
            x -= w / 2
        elif anchor == "end":
            x -= w
        pen = SVGPathPen(self.gs, ntos=lambda n: ("%.1f" % n).rstrip("0").rstrip("."))
        cx = 0
        for info, p in zip(infos, pos):
            tp = TransformPen(pen, (s, 0, 0, -s, x + (cx + p.x_offset) * s, y - p.y_offset * s))
            self.gs[self.order[info.codepoint]].draw(tp)
            cx += p.x_advance
        d = pen.getCommands()
        return f'<path fill="{fill}" d="{d}"/>' if d else ""


def wrap(face, text, size, width, max_lines, where):
    lines, cur = [], ""
    for word in text.split():
        cand = (cur + " " + word).strip()
        if face.width(cand, size) <= width or not cur:
            cur = cand
        else:
            lines.append(cur)
            cur = word
    if cur:
        lines.append(cur)
    if len(lines) > max_lines:
        WARNINGS.append(f"{where}: trimmed to {max_lines} lines: {text!r}")
    return lines[:max_lines]


def svg(w, h, label, body):
    return (
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {w} {h}" width="{w}" height="{h}" '
        f'role="img" aria-label="{html.escape(label, quote=True)}">'
        + "".join(body)
        + "</svg>"
    )


def seal_medallion(cx, cy, r, t, theme):
    """Profile avatar framed by a subtly rotating Rub el Hizb geometry & warm titanium/gold orbit."""
    f = SEALS / "avatar.jpg"
    if not f.exists():
        f = SEALS / f"seal-{theme}.jpg"
    sq = r * 1.66
    sx, sy = cx - sq / 2, cy - sq / 2
    out = [
        # Soft radial aura
        f'<circle cx="{cx}" cy="{cy}" r="{r + 36}" fill="url(#sealGlow)"/>',
        # Rotating Rub el Hizb geometric frame
        f'<g opacity="0.34">'
        f'<rect x="{sx:.1f}" y="{sy:.1f}" width="{sq:.1f}" height="{sq:.1f}" rx="4" fill="none" stroke="{t["accent"]}" stroke-width="1.2"/>'
        f'<rect x="{sx:.1f}" y="{sy:.1f}" width="{sq:.1f}" height="{sq:.1f}" rx="4" fill="none" stroke="{t["gold"]}" stroke-width="1.2" transform="rotate(45 {cx} {cy})"/>'
        f'<animateTransform attributeName="transform" type="rotate" from="0 {cx} {cy}" to="360 {cx} {cy}" dur="140s" repeatCount="indefinite"/>'
        f'</g>',
        # Precision dashed orbit with 4 cardinal beads
        f'<g>'
        f'<circle cx="{cx}" cy="{cy}" r="{r + 16}" fill="none" stroke="{t["accent"]}" stroke-width="1.2" stroke-dasharray="3 8" opacity="0.65"/>'
        f'<circle cx="{cx}" cy="{cy - r - 16}" r="2.6" fill="{t["accent"]}"/>'
        f'<circle cx="{cx + r + 16}" cy="{cy}" r="2.2" fill="{t["gold"]}" opacity="0.85"/>'
        f'<circle cx="{cx}" cy="{cy + r + 16}" r="2.6" fill="{t["accent"]}"/>'
        f'<circle cx="{cx - r - 16}" cy="{cy}" r="2.2" fill="{t["gold"]}" opacity="0.85"/>'
        f'<animateTransform attributeName="transform" type="rotate" from="360 {cx} {cy}" to="0 {cx} {cy}" dur="90s" repeatCount="indefinite"/>'
        f'</g>',
    ]
    if f.exists():
        data = base64.b64encode(f.read_bytes()).decode()
        out.append(
            f'<clipPath id="sealClip"><circle cx="{cx}" cy="{cy}" r="{r}"/></clipPath>'
            f'<image href="data:image/jpeg;base64,{data}" x="{cx - r}" y="{cy - r}" width="{r * 2}" height="{r * 2}" clip-path="url(#sealClip)"/>'
        )
    else:
        out.append(f'<circle cx="{cx}" cy="{cy}" r="{r}" fill="{t["logo_bg"]}"/>')
    out.append(f'<circle cx="{cx}" cy="{cy}" r="{r}" fill="none" stroke="{t["accent"]}" stroke-width="2.2"/>')
    return "".join(out)


def typing(face, phrases, x, y, size, t):
    type_s, hold, del_s, gap = 0.055, 2.1, 0.022, 0.35
    tcur, spans = 0.0, []
    for p in phrases:
        n = len(p)
        steps = [(tcur + i * type_s, face.width(p[:i], size)) for i in range(n + 1)]
        tcur += n * type_s + hold
        steps += [(tcur + (n - i) * del_s, face.width(p[:i], size)) for i in range(n, -1, -1)]
        tcur += n * del_s + gap
        spans.append(steps)
    total = max(tcur, 1.0)
    clips, texts, caret_vals = [], [], {0.0: 0.0}
    for k, (p, steps) in enumerate(zip(phrases, spans)):
        vals = {0.0: 0.0}
        for tt, w in steps:
            vals[round(tt / total, 4)] = w
            caret_vals[round(tt / total, 4)] = w
        kt = sorted(vals)
        clips.append(
            f'<clipPath id="tp{k}"><rect x="{x}" y="{y - size}" height="{size * 1.45}" width="0">'
            f'<animate attributeName="width" calcMode="discrete" dur="{total:.2f}s" repeatCount="indefinite" '
            f'keyTimes="{";".join(f"{v:.4f}" for v in kt)}" values="{";".join(f"{vals[v]:.1f}" for v in kt)}"/>'
            f'</rect></clipPath>'
        )
        texts.append(f'<g clip-path="url(#tp{k})">{face.path(p, x, y, size, t["accent"])}</g>')
    ck = sorted(caret_vals)
    caret = (
        f'<rect x="{x}" y="{y - size * 0.82}" width="{size * 0.48:.1f}" height="{size * 1.02:.1f}" rx="2" fill="{t["accent"]}" opacity="0.9">'
        f'<animate attributeName="x" calcMode="discrete" dur="{total:.2f}s" repeatCount="indefinite" '
        f'keyTimes="{";".join(f"{v:.4f}" for v in ck)}" values="{";".join(f"{x + caret_vals[v] + 3:.1f}" for v in ck)}"/>'
        f'<animate attributeName="opacity" values="0.9;0.9;0;0" keyTimes="0;0.5;0.5;1" dur="1s" repeatCount="indefinite"/></rect>'
    )
    return "<defs>" + "".join(clips) + "</defs>" + "".join(texts) + caret


def signal_chain(nodes, hot, t, tag):
    path = "M" + " L".join(f"{x} {y}" for x, y in nodes)
    length = sum(((a[0] - b[0]) ** 2 + (a[1] - b[1]) ** 2) ** 0.5 for a, b in zip(nodes, nodes[1:]))
    out = [
        f'<path id="g{tag}" d="{path}" fill="none" stroke="{t["line"]}" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round" '
        f'stroke-dasharray="{length:.0f}" stroke-dashoffset="{length:.0f}">'
        f'<animate attributeName="stroke-dashoffset" from="{length:.0f}" to="0" dur="1.5s" begin="0.15s" fill="freeze"/></path>'
    ]
    for i, (nx, ny) in enumerate(nodes):
        if i in hot:
            out.append(
                f'<circle cx="{nx}" cy="{ny}" r="7" fill="none" stroke="{t["accent"]}" stroke-width="1.6" opacity="0">'
                f'<animate attributeName="r" values="7;18" dur="2.6s" begin="{1.0 + i * 0.3:.1f}s" repeatCount="indefinite"/>'
                f'<animate attributeName="opacity" values="0.65;0" dur="2.6s" begin="{1.0 + i * 0.3:.1f}s" repeatCount="indefinite"/></circle>'
                f'<circle cx="{nx}" cy="{ny}" r="6.5" fill="{t["accent"]}"/>'
            )
        else:
            out.append(f'<circle cx="{nx}" cy="{ny}" r="4.5" fill="{t["node"]}"/>')
    out.append(
        f'<circle r="3.6" fill="{t["accent"]}" opacity="0">'
        f'<animate attributeName="opacity" from="0" to="1" dur="0.3s" begin="1.7s" fill="freeze"/>'
        f'<animateMotion dur="7s" begin="1.7s" repeatCount="indefinite" keyPoints="0;1;0" keyTimes="0;0.5;1" calcMode="linear">'
        f'<mpath href="#g{tag}"/></animateMotion></circle>'
    )
    return "".join(out)


class Painter:
    def __init__(self, fonts: Path, out: Path):
        self.out = out
        self.inter5 = Face(fonts / "inter-500.woff")
        self.inter6 = Face(fonts / "inter-600.woff")
        self.inter8 = Face(fonts / "inter-800.woff")
        self.mono5 = Face(fonts / "jbm-500.woff")
        self.mono7 = Face(fonts / "jbm-700.woff")

    def save(self, name, text):
        (self.out / name).write_text(text, encoding="utf-8")

    def header(self, theme, h):
        t = THEMES[theme]
        W, H = 960, 354
        loc = h.get("location", "ASTANA, KZ · UTC+5")
        loc_w = self.mono7.width(loc, 11.5) + 34
        body = [
            f'<defs>'
            f'<linearGradient id="hbg" x1="0" y1="0" x2="1" y2="1">'
            f'<stop offset="0%" stop-color="{t["bg0"]}"/><stop offset="100%" stop-color="{t["bg1"]}"/></linearGradient>'
            f'<radialGradient id="sealGlow" cx="50%" cy="50%" r="50%">'
            f'<stop offset="0%" stop-color="{t["accent"]}" stop-opacity="0.22"/>'
            f'<stop offset="55%" stop-color="{t["accent"]}" stop-opacity="0.04"/>'
            f'<stop offset="100%" stop-color="{t["accent"]}" stop-opacity="0"/></radialGradient>'
            f'<linearGradient id="rule" x1="0" y1="0" x2="1" y2="0">'
            f'<stop offset="0%" stop-color="{t["accent"]}"/>'
            f'<stop offset="28%" stop-color="{t["gold"]}" stop-opacity="0.8"/>'
            f'<stop offset="65%" stop-color="{t["border"]}"/>'
            f'<stop offset="100%" stop-color="{t["border"]}" stop-opacity="0.15"/></linearGradient>'
            f'<pattern id="dots" width="24" height="24" patternUnits="userSpaceOnUse">'
            f'<circle cx="1.5" cy="1.5" r="1" fill="{t["grid"]}" opacity="0.8"/></pattern>'
            f'<clipPath id="hclip"><rect x="0" y="0" width="{W}" height="{H}" rx="22"/></clipPath>'
            f'</defs>',
            f'<g clip-path="url(#hclip)">',
            f'<rect width="{W}" height="{H}" fill="url(#hbg)"/>',
            f'<rect width="{W}" height="{H}" fill="url(#dots)"/>',
            # Subtle top-right corner ticks
            f'<path d="M22 36 V22 H36 M{W - 36} 22 H{W - 22} V36" fill="none" stroke="{t["border"]}" stroke-width="1.3"/>',
            # Seal Medallion (left)
            seal_medallion(122, 114, 62, t, theme),
            # Location live pill (top right)
            f'<rect x="{W - 34 - loc_w:.1f}" y="30" width="{loc_w:.1f}" height="28" rx="14" fill="{t["status_bg"]}" stroke="{t["border_feat"]}" stroke-width="1.1"/>',
            f'<circle cx="{W - 34 - loc_w + 15:.1f}" cy="44" r="3.8" fill="{t["accent"]}">'
            f'<animate attributeName="opacity" values="1;0.35;1" dur="2.2s" repeatCount="indefinite"/></circle>',
            self.mono7.path(loc, W - 34 - loc_w + 26, 48, 11.5, t["accent"]),
            # Name, Role, Typewriter
            self.inter8.path(h["name"], 230, 102, 52, t["ink"]),
            self.inter6.path(h["title"], 232, 140, 22, t["sub"]),
            self.mono7.path(">", 232, 180, 19, t["gold"]),
            typing(self.mono7, h["phrases"], 252, 180, 19, t),
            # Gradient architectural divider
            f'<rect x="34" y="216" width="{W - 68}" height="1.6" fill="url(#rule)"/>',
        ]
        # 4 Highlight KPI tiles (y=236..326)
        highlights = h.get("highlights", [])[:4]
        if highlights:
            gap = 14
            tw = (W - 68 - gap * (len(highlights) - 1)) / len(highlights)
            for idx, item in enumerate(highlights):
                tx = 34 + idx * (tw + gap)
                is_first = idx == 0
                fill = t["card_feat0"] if is_first else t["card"]
                stroke = t["border_feat"] if is_first else t["border"]
                val_fill = t["ink"]
                note_fill = t["accent"] if is_first else t["muted"]
                body.append(
                    f'<rect x="{tx:.1f}" y="236" width="{tw:.1f}" height="88" rx="14" fill="{fill}" stroke="{stroke}" stroke-width="1.2"/>'
                    + self.mono7.path(item["label"], tx + 16, 258, 10.5, t["accent"] if is_first else t["muted"])
                    + self.inter8.path(item["value"], tx + 16, 288, 20, val_fill)
                    + self.mono5.path(item["note"], tx + 16, 311, 12, note_fill)
                )
        body.append("</g>")
        body.append(f'<rect x="1" y="1" width="{W - 2}" height="{H - 2}" rx="22" fill="none" stroke="{t["border"]}" stroke-width="1.5"/>')
        self.save(f"header-{theme}.svg", svg(W, H, f"{h['name']} — {h['title']}", body))

    def pill(self, x, y, text, t):
        w = self.mono5.width(text, 12.5) + 20
        return (
            f'<rect x="{x:.1f}" y="{y}" width="{w:.1f}" height="25" rx="12.5" fill="{t["pill"]}" stroke="{t["pill_border"]}" stroke-width="1"/>'
            + self.mono5.path(text, x + 10, y + 16.5, 12.5, t["sub"])
        ), w

    def card(self, theme, c):
        t = THEMES[theme]
        W, H = 468, 256
        feat = bool(c.get("featured"))
        mark = c.get("mark") or c["title"][:1]
        bg_id = f"cbg_{c['file'].replace('-', '_')}"
        stroke = t["border_feat"] if feat else t["border"]
        top_bar = t["accent"] if feat else t["gold"]
        out = [
            f'<defs>'
            f'<linearGradient id="{bg_id}" x1="0" y1="0" x2="0" y2="1">'
            f'<stop offset="0%" stop-color="{t["card_feat0"] if feat else t["card"]}"/>'
            f'<stop offset="100%" stop-color="{t["card_feat1"] if feat else t["card"]}"/></linearGradient>'
            f'<clipPath id="cc"><rect x="1" y="1" width="{W - 2}" height="{H - 2}" rx="18"/></clipPath>'
            f'</defs>',
            f'<rect x="1" y="1" width="{W - 2}" height="{H - 2}" rx="18" fill="url(#{bg_id})"/>',
            f'<rect x="0" y="0" width="{W}" height="4" fill="{top_bar}" clip-path="url(#cc)"/>',
            f'<rect x="1" y="1" width="{W - 2}" height="{H - 2}" rx="18" fill="none" stroke="{stroke}" stroke-width="1.4"/>',
            # Emblem square
            f'<rect x="24" y="26" width="44" height="44" rx="11" fill="{t["logo_bg"]}" stroke="{t["border_feat"] if feat else t["border"]}" stroke-width="1.2"/>',
            self.mono7.path(mark, 46, 55, 19 if len(mark) == 1 else 15.5, t["logo_fg"], anchor="middle"),
            f'<circle cx="62" cy="32" r="4" fill="{t["accent"] if feat else t["gold"]}"/>',
        ]
        sw = (self.mono7.width(c["status"], 11.5) + 18) if c.get("status") else 0
        max_title_w = (W - 24 - sw - 14 - 82) if sw else (W - 24 - 82)
        title_size = 23
        while title_size > 16 and self.inter8.width(c["title"], title_size) > max_title_w:
            title_size -= 1
        out.append(self.inter8.path(c["title"], 82, 55, title_size, t["ink"]))
        if c.get("status"):
            out.append(
                f'<rect x="{W - 24 - sw:.1f}" y="35" width="{sw:.1f}" height="24" rx="12" fill="{t["status_bg"] if feat else t["pill"]}" '
                f'stroke="{t["border_feat"] if feat else t["pill_border"]}" stroke-width="1.1"/>'
            )
            out.append(
                self.mono7.path(c["status"], W - 24 - sw / 2, 51, 11.5, t["accent"] if feat else t["sub"], anchor="middle")
            )
        for i, line in enumerate(wrap(self.inter5, c["text"], 15, W - 48, 3, f"card {c['file']}")):
            out.append(self.inter5.path(line, 24, 102 + i * 22.5, 15, t["sub"]))
        x = 24
        for tag in c.get("tags", []):
            p, w = self.pill(x, 171, tag, t)
            if x + w > W - 24:
                WARNINGS.append(f"card {c['file']}: tag overflow {tag!r}")
                break
            out.append(p)
            x += w + 8
        if c.get("footer"):
            out.append(f'<path d="M24 {H - 44} H{W - 24}" stroke="{t["border"]}" stroke-width="1.1"/>')
            out.append(f'<circle cx="30" cy="{H - 22}" r="4.2" fill="{t["accent"] if feat else t["gold"]}"/>')
            out.append(self.mono5.path(c["footer"], 43, H - 17.5, 12.5, t["muted"]))
        self.save(f"card-{c['file']}-{theme}.svg", svg(W, H, f"{c['title']}: {c['text']}", out))

    def now_banner(self, theme, n):
        t = THEMES[theme]
        W, H = 960, 112
        items = n.get("items", [])[:3]
        out = [
            f'<rect x="1" y="1" width="{W - 2}" height="{H - 2}" rx="18" fill="{t["card"]}" stroke="{t["border"]}" stroke-width="1.4"/>',
            f'<circle cx="32" cy="30" r="4.5" fill="{t["accent"]}">'
            f'<animate attributeName="opacity" values="1;0.3;1" dur="2s" repeatCount="indefinite"/></circle>',
            self.mono7.path(n["title"], 46, 34, 12, t["accent"]),
            f'<line x1="24" y1="48" x2="{W - 24}" y2="48" stroke="{t["border"]}" stroke-width="1"/>',
        ]
        col_w = (W - 48) / max(len(items), 1)
        for idx, item in enumerate(items):
            cx = 24 + idx * col_w
            if idx > 0:
                out.append(f'<line x1="{cx - 10:.1f}" y1="58" x2="{cx - 10:.1f}" y2="{H - 16}" stroke="{t["border"]}" stroke-width="1"/>')
            out.append(self.mono7.path(item["head"].upper(), cx + 8, 72, 11, t["muted"]))
            out.append(self.inter6.path(item["text"], cx + 8, 95, 15.5, t["ink"]))
        label = n["title"] + ": " + "; ".join(f"{i['head']} {i['text']}" for i in items)
        self.save(f"card-now-{theme}.svg", svg(W, H, label, out))

    def section(self, theme, slug, text):
        t = THEMES[theme]
        W, H = 960, 50
        w = self.inter8.width(text, 24)
        # Subtle Rub el Hizb diamond marker
        out = [
            f'<g transform="translate(12 26)">'
            f'<rect x="-6" y="-6" width="12" height="12" rx="1.5" fill="none" stroke="{t["accent"]}" stroke-width="1.6"/>'
            f'<rect x="-6" y="-6" width="12" height="12" rx="1.5" fill="none" stroke="{t["accent"]}" stroke-width="1.6" transform="rotate(45)"/>'
            f'<circle cx="0" cy="0" r="2.2" fill="{t["gold"]}"/>'
            f'</g>',
            self.inter8.path(text, 30, 34, 24, t["ink"]),
            f'<path d="M{46 + w:.0f} 26 H{W - 4}" stroke="{t["line"]}" stroke-width="1.6" stroke-linecap="round" stroke-dasharray="2 8"/>',
        ]
        self.save(f"title-{slug}-{theme}.svg", svg(W, H, text, out))

    def footer(self, theme):
        t = THEMES[theme]
        W, H = 960, 70
        nodes = [(24, 44), (160, 22), (310, 48), (480, 24), (650, 48), (800, 22), (936, 42)]
        self.save(f"footer-{theme}.svg", svg(W, H, "", [signal_chain(nodes, {1, 3, 5}, t, "f")]))


def render_readme(content: dict, repo: str = "hikkian/hikkian") -> str:
    raw = f"https://raw.githubusercontent.com/{repo}/output"
    h = content["header"]

    def pic(name: str, alt: str, width: str = "100%") -> str:
        return (
            f'<picture>'
            f'<source media="(prefers-color-scheme: dark)" srcset="{raw}/{name}-dark.svg">'
            f'<img src="{raw}/{name}-light.svg" width="{width}" alt="{html.escape(alt, quote=True)}">'
            f'</picture>'
        )

    link_badges = []
    for lk in content.get("links", []):
        lbl = urllib.parse.quote(lk["label"], safe="")
        val = urllib.parse.quote(lk["value"], safe="")
        logo = urllib.parse.quote(lk.get("logo", ""), safe="")
        badge = f"https://img.shields.io/badge/{lbl}-{val}-131519?style=for-the-badge&logo={logo}&logoColor=F4F1EA&labelColor=8C632B"
        link_badges.append(f'<a href="{lk["url"]}"><img src="{badge}" alt="{html.escape(lk["label"], quote=True)}"></a>')

    about = content.get("about", {})
    bullets_md = "<br>\n".join(f"**{b['head']}** · {b['text']}" for b in about.get("bullets", []))

    cards_html = []
    for c in content.get("cards", []):
        p = pic(f"card-{c['file']}", c["title"], width="49%")
        if c.get("url"):
            cards_html.append(f'  <a href="{c["url"]}">{p}</a>')
        else:
            cards_html.append(f"  {p}")

    stack = content.get("stack", {})
    icons = urllib.parse.quote(",".join(stack.get("icons", [])), safe="")
    perline = min(len(stack.get("icons", [])), 10) or 8
    ai_tags = " · ".join(f"<code>{html.escape(x)}</code>" for x in stack.get("ai_tags", []))

    t = content["titles"]
    return f"""<!-- Generated from content.toml via tools/gen_assets.py --readme README.md -->
<div align="center">

{pic("header", f"{h['name']} — {h['title']}")}

<br/>

{" ".join(link_badges)}

</div>

{pic("title-about", t["about"])}

{about.get("intro", "")}

{bullets_md}

{pic("title-projects", t["projects"])}

<p align="center">
{chr(10).join(cards_html)}
</p>

<p align="center">
  {pic("card-now", content["now"]["title"])}
</p>

{pic("title-stack", t["stack"])}

<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="https://skillicons.dev/icons?i={icons}&theme=dark&perline={perline}">
    <img src="https://skillicons.dev/icons?i={icons}&theme=light&perline={perline}" width="540" alt="Tech stack">
  </picture>
</p>

<p align="center"><b>AI &amp; Systems:</b> {ai_tags}</p>

{pic("title-activity", t["activity"])}

{pic("snake", "Contribution graph")}

{pic("footer", "")}
"""


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("content", help="Path to content.toml")
    ap.add_argument("out", help="Output directory for generated SVGs")
    ap.add_argument("--readme", help="Optional path to regenerate README.md from content.toml")
    args = ap.parse_args()

    content = tomllib.loads(Path(args.content).read_text(encoding="utf-8"))
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    p = Painter(fonts_dir(), out)
    for theme in THEMES:
        p.header(theme, content["header"])
        for c in content["cards"]:
            p.card(theme, c)
        p.now_banner(theme, content["now"])
        p.footer(theme)
        for slug, text in content["titles"].items():
            p.section(theme, slug, text)

    if args.readme:
        Path(args.readme).write_text(render_readme(content), encoding="utf-8")
        print(f"updated {args.readme}")

    for w in dict.fromkeys(WARNINGS):
        print("warning:", w)
    print(f"{len(list(out.glob('*.svg')))} pictures in {out}")


if __name__ == "__main__":
    main()
