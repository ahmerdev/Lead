"""Branding of the TOOL itself (this dashboard): name, logo, main colour, highlight colour and font.

This is separate from the PORTFOLIO branding (agency logo, colours and font shown to clients on the public portfolio,
proposals and emails). Nothing in here touches those.

The colours are handed to the pages as CSS variables. Tailwind's `indigo` / `violet` palettes (the main colour of the
dashboard: buttons, active menu, links, focus rings) and the `tool` colour (the highlight: logo tile, tab bar, progress
bar) read those variables, so one value re-colours every page, including pages inside the in-app tabs.
"""
import colorsys
import re

DEFAULT_NAME = 'LeadRadar AI'
DEFAULT_PRIMARY = '#4f46e5'
DEFAULT_ACCENT = '#FF5B26'
DEFAULT_FONT = 'Plus Jakarta Sans'

_HEX = re.compile(r'^#[0-9a-fA-F]{6}$')
SHADES = (50, 100, 200, 300, 400, 500, 600, 700, 800, 900, 950)

# Tailwind's own palettes, so the default look is exactly what it was before this feature existed.
TAILWIND_INDIGO = {50: (238, 242, 255), 100: (224, 231, 255), 200: (199, 210, 254), 300: (165, 180, 252), 400: (129, 140, 248),
                   500: (99, 102, 241), 600: (79, 70, 229), 700: (67, 56, 202), 800: (55, 48, 163), 900: (49, 46, 129), 950: (30, 27, 75)}
TAILWIND_VIOLET = {50: (245, 243, 255), 100: (237, 233, 254), 200: (221, 214, 254), 300: (196, 181, 253), 400: (167, 139, 250),
                   500: (139, 92, 246), 600: (124, 58, 237), 700: (109, 40, 217), 800: (91, 33, 182), 900: (76, 29, 149), 950: (46, 16, 101)}

# Weights each font really has on Google Fonts (asking for one it lacks makes the whole request fail).
_WEIGHTS = {'Space Grotesk': '400;500;600;700'}
_ALL_WEIGHTS = '400;500;600;700;800;900'


def clean_hex(value, default):
    value = (value or '').strip()
    return value.lower() if _HEX.match(value) else default.lower()


def to_rgb(value):
    value = value.lstrip('#')
    return tuple(int(value[i:i + 2], 16) for i in (0, 2, 4))


def to_hex(rgb):
    return '#%02x%02x%02x' % tuple(max(0, min(255, int(round(c)))) for c in rgb)


def mix(a, b, t):
    """t = 0 gives a, t = 1 gives b."""
    return tuple(a[i] + (b[i] - a[i]) * t for i in range(3))


def ramp(hex_color):
    """Tailwind-like 50..950 shades around one colour. The colour itself is the 600 shade (the usual button colour)."""
    base = to_rgb(hex_color)
    white, black = (255, 255, 255), (0, 0, 0)
    return {
        50: mix(base, white, .93), 100: mix(base, white, .86), 200: mix(base, white, .72), 300: mix(base, white, .54),
        400: mix(base, white, .32), 500: mix(base, white, .14), 600: base,
        700: mix(base, black, .16), 800: mix(base, black, .32), 900: mix(base, black, .48), 950: mix(base, black, .68),
    }


def partner(hex_color):
    """The second colour of the dashboard's gradients (violet next to indigo): same colour, hue turned a little."""
    r, g, b = (c / 255 for c in to_rgb(hex_color))
    h, l, s = colorsys.rgb_to_hls(r, g, b)
    r, g, b = colorsys.hls_to_rgb((h + 0.07) % 1.0, l, s)
    return to_hex((r * 255, g * 255, b * 255))


def _vars(prefix, palette):
    return ''.join('--lr-%s-%d:%d %d %d;' % ((prefix, shade) + tuple(int(round(c)) for c in palette[shade])) for shade in SHADES)


def theme_css(primary, accent):
    """The :root block with every colour variable the pages use."""
    primary, accent = clean_hex(primary, DEFAULT_PRIMARY), clean_hex(accent, DEFAULT_ACCENT)
    if primary == DEFAULT_PRIMARY.lower():
        indigo, violet = TAILWIND_INDIGO, TAILWIND_VIOLET
    else:
        indigo, violet = ramp(primary), ramp(partner(primary))
    soft = '#ff8c66' if accent == DEFAULT_ACCENT.lower() else to_hex(mix(to_rgb(accent), (255, 255, 255), .30))
    a, s = to_rgb(accent), to_rgb(soft)
    return (':root{' + _vars('p', indigo) + _vars('v', violet) +
            '--lr-a:%s;--lr-a2:%s;--lr-a-rgb:%d %d %d;--lr-a2-rgb:%d %d %d;}' % ((accent, soft) + a + s))


def font_link(font):
    """Google Fonts address for the chosen font, or '' for the default (already loaded by the page)."""
    if not font or font == DEFAULT_FONT:
        return ''
    return 'https://fonts.googleapis.com/css2?family=%s:wght@%s&display=swap' % (font.replace(' ', '+'), _WEIGHTS.get(font, _ALL_WEIGHTS))


def tool_brand(s, allowed_fonts=None):
    """Everything base.html needs, from a UserSettings row. Safe to put straight into the page: every value is validated."""
    primary = clean_hex(getattr(s, 'tool_primary_color', ''), DEFAULT_PRIMARY)
    accent = clean_hex(getattr(s, 'tool_accent_color', ''), DEFAULT_ACCENT)
    font = getattr(s, 'tool_font_family', '') or DEFAULT_FONT
    if allowed_fonts is not None and font not in allowed_fonts:
        font = DEFAULT_FONT
    name = (getattr(s, 'tool_name', '') or '').strip() or DEFAULT_NAME
    logo = ''
    try:
        if getattr(s, 'tool_logo_file', None):
            logo = s.tool_logo_file.url
    except Exception:
        logo = ''
    logo = logo or (getattr(s, 'tool_logo_url', '') or '')
    return {
        'name': name, 'short': name if name != DEFAULT_NAME else 'LeadRadar', 'logo': logo, 'font': font, 'font_link': font_link(font),
        'primary': primary, 'accent': accent, 'css': theme_css(primary, accent),
        'is_default': (name == DEFAULT_NAME and not logo and font == DEFAULT_FONT
                       and primary == DEFAULT_PRIMARY.lower() and accent == DEFAULT_ACCENT.lower()),
    }
