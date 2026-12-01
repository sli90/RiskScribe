"""Measure and render the SAME font outlines; no browser font substitution.

The v1 text shaper uses explicit glyph advances without kerning. It supports
the English/Latin cases in this pilot, not complex-script shaping. Every glyph
is embedded as a vector path and its original text remains in SVG metadata.
"""
from functools import lru_cache
from pathlib import Path
from fontTools.ttLib import TTFont
from fontTools.pens.boundsPen import BoundsPen
from fontTools.pens.svgPathPen import SVGPathPen

ROOT = Path(__file__).resolve().parents[1]


class Fonts:
    def __init__(self):
        self.fonts = {}
        for style, filename in [('regular', 'DejaVuSans.ttf'), ('bold', 'DejaVuSans-Bold.ttf')]:
            f = TTFont(ROOT / 'resources' / 'fonts' / filename)
            self.fonts[style] = (f, f.getGlyphSet(), f.getBestCmap(), f['head'].unitsPerEm)

    @lru_cache(maxsize=2048)
    def glyph(self, char, style='regular'):
        f, glyphs, cmap, upem = self.fonts[style]
        if ord(char) not in cmap:
            raise ValueError(f'Unsupported glyph U+{ord(char):04X}; no silent substitution')
        name = cmap[ord(char)]
        bounds = BoundsPen(glyphs)
        glyphs[name].draw(bounds)
        path = SVGPathPen(glyphs)
        glyphs[name].draw(path)
        return f['hmtx'][name][0], bounds.bounds, path.getCommands(), upem

    @lru_cache(maxsize=100000)
    def metrics(self, text, size, style='regular'):
        advance, left, right, bottom, top = 0., 0., 0., 0., 0.
        for c in text:
            a, box, _, upem = self.glyph(c, style)
            scale = size / upem
            if box:
                left = min(left, advance + box[0] * scale)
                right = max(right, advance + box[2] * scale)
                bottom = min(bottom, box[1] * scale)
                top = max(top, box[3] * scale)
            advance += a * scale
        return {'width': max(advance, right) - left, 'left': left,
                'right': right, 'bottom': bottom, 'top': top, 'advance': advance}

    @lru_cache(maxsize=100000)
    def wrap(self, text, width, size, style='regular'):
        if width <= 0:
            raise ValueError('Nonpositive text width')
        result = []
        for paragraph in text.split('\n'):
            current = ''
            for word in paragraph.split():
                proposed = (current + ' ' + word).strip()
                if self.metrics(proposed, size, style)['width'] <= width:
                    current = proposed
                else:
                    if current:
                        result.append(current)
                    if self.metrics(word, size, style)['width'] > width:
                        # Exact characters preserved; long URLs/tokens may break.
                        current = ''
                        for char in word:
                            if self.metrics(current + char, size, style)['width'] > width:
                                if not current:
                                    raise ValueError('Region narrower than a single glyph')
                                result.append(current)
                                current = ''
                            current += char
                    else:
                        current = word
            result.append(current)
        return tuple(result)


FONTS = Fonts()
