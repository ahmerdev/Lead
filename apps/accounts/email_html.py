"""Turns the plain text of an outgoing business email into a clean, professional HTML email (LinkedIn style).

The plain text is still sent as the alternative part, so every mail app shows something sensible. Everything is built
from the text that was already going out: paragraphs, the portfolio link, the signature, the footer and the opt-out link
are recognised and given their own place instead of being dumped as one block of text.
"""
import re
from urllib.parse import quote

from django.utils.html import escape

FONT = "-apple-system,BlinkMacSystemFont,'Segoe UI',Roboto,'Helvetica Neue',Arial,sans-serif"
URL_RE = re.compile(r'(https?://[^\s<>"\']+)')
HEX_RE = re.compile(r'^#[0-9a-fA-F]{6}$')
PORTFOLIO_RE = re.compile(r'You can see some of my recent live projects here:\s*(https?://\S+)', re.IGNORECASE)
UNSUB_RE = re.compile(r'\n*To stop receiving these emails:\s*(https?://\S+)\s*$')


def _brand(s):
    c = (getattr(s, 'brand_color', '') or '').strip()
    return c if HEX_RE.match(c) else '#0a66c2'


def _linkify(escaped, color):
    def sub(m):
        url = m.group(1)
        tail = ''
        while url and url[-1] in '.,;:)!?':
            tail = url[-1] + tail
            url = url[:-1]
        return f'<a href="{url}" style="color:{color};text-decoration:underline;">{url}</a>{tail}'
    return URL_RE.sub(sub, escaped)


def _paragraph(text, color):
    lines = [escape(line.rstrip()) for line in text.split('\n')]
    return _linkify('<br>'.join(lines), color)


def _logo_url(user, s):
    if getattr(s, 'logo_url', ''):
        return s.logo_url
    f = getattr(s, 'logo_file', None)
    if f:
        from .services import base_public_url
        base = base_public_url(user)
        if base:
            try:
                return base + f.url
            except ValueError:
                return ''
    return ''


def _button(url, label, color, filled=True):
    if filled:
        style = f'background:{color};color:#ffffff;border:1px solid {color};'
    else:
        style = f'background:#ffffff;color:{color};border:1px solid {color};'
    return (f'<a href="{escape(url)}" target="_blank" style="display:inline-block;padding:11px 24px;border-radius:24px;{style}'
            f'font-family:{FONT};font-size:15px;font-weight:600;line-height:20px;text-decoration:none;margin:0 10px 10px 0;">{escape(label)}</a>')


def split_message(body, signature=''):
    """Plain text -> (paragraphs, portfolio_url, signature_lines, footer_text, unsubscribe_url)."""
    text = (body or '').replace('\r\n', '\n').strip()
    unsub = ''
    m = UNSUB_RE.search(text)
    if m:
        unsub = m.group(1)
        text = text[:m.start()].rstrip()
    main, footer = text, ''
    if '\n--\n' in text:
        main, footer = text.split('\n--\n', 1)
    elif text.startswith('--\n'):
        main, footer = '', text[3:]
    main, footer = main.strip(), footer.strip()
    m = UNSUB_RE.search(footer)
    if m:
        unsub = unsub or m.group(1)
        footer = footer[:m.start()].rstrip()

    portfolio = ''
    m = PORTFOLIO_RE.search(main)
    if m:
        portfolio = m.group(1).rstrip('.,;')
        main = (main[:m.start()] + main[m.end():]).strip()

    sig_lines = []
    sig = (signature or '').replace('\r\n', '\n').strip()
    if sig and main.rstrip().endswith(sig):
        main = main.rstrip()[:-len(sig)].rstrip()
        sig_lines = [ln.rstrip() for ln in sig.split('\n') if ln.strip()]

    paragraphs = [p.strip('\n') for p in re.split(r'\n\s*\n', main) if p.strip()]
    return paragraphs, portfolio, sig_lines, footer, unsub


def build_html_email(user, subject, body):
    from .services import get_user_settings
    s = get_user_settings(user)
    color = _brand(s)
    agency = (s.agency_name or s.from_name or user.full_name or user.username or '').strip()
    sender = (s.from_name or user.full_name or user.username or '').strip()
    paragraphs, portfolio, sig_lines, footer, unsub = split_message(body, s.email_signature)

    # when the signature is written as the last paragraph(s) ("Regards, Ali"), keep it together as a sign-off
    signoff = ''
    if len(paragraphs) > 1 and len(paragraphs[-1].split('\n')) <= 4 and re.match(r'^(regards|best|thanks|thank you|sincerely|cheers|warm|kind)', paragraphs[-1].strip(), re.IGNORECASE):
        signoff = paragraphs.pop()

    body_html = ''.join(
        f'<p style="margin:0 0 16px 0;font-family:{FONT};font-size:15px;line-height:24px;color:#1d2226;">{_paragraph(p, color)}</p>'
        for p in paragraphs)
    if signoff:
        body_html += f'<p style="margin:8px 0 0 0;font-family:{FONT};font-size:15px;line-height:24px;color:#1d2226;">{_paragraph(signoff, color)}</p>'

    buttons = ''
    booking = (getattr(s, 'booking_link', '') or '').strip()
    if booking and booking not in body:
        buttons += _button(booking, 'Book a free 15-minute call', color, True)
    if portfolio:
        buttons += _button(portfolio, 'See our recent work', color, not buttons)
    buttons_html = f'<div style="padding:18px 0 0 0;">{buttons}</div>' if buttons else ''

    # logo / avatar
    logo = _logo_url(user, s)
    initial = escape((agency or sender or 'L')[:1].upper())
    if logo:
        mark = f'<img src="{escape(logo)}" alt="{escape(agency)}" height="36" style="display:block;border:0;height:36px;max-width:160px;border-radius:6px;">'
    else:
        mark = (f'<div style="width:36px;height:36px;border-radius:8px;background:{color};color:#ffffff;font-family:{FONT};'
                f'font-size:18px;font-weight:700;line-height:36px;text-align:center;">{initial}</div>')
    header = (f'<table role="presentation" cellpadding="0" cellspacing="0" border="0" style="margin:0 0 14px 0;"><tr>'
              f'<td style="vertical-align:middle;">{mark}</td>'
              f'<td style="vertical-align:middle;padding-left:10px;font-family:{FONT};font-size:16px;font-weight:700;color:#1d2226;">{escape(agency)}</td>'
              f'</tr></table>') if agency or logo else ''

    # sender card
    contact = []
    if s.agency_website:
        site = s.agency_website.strip()
        contact.append(f'<a href="{escape(site)}" style="color:{color};text-decoration:none;">{escape(re.sub(r"^https?://", "", site).rstrip("/"))}</a>')
    digits = re.sub(r'\D', '', s.whatsapp_number or '')
    if digits:
        contact.append(f'<a href="https://wa.me/{digits}" style="color:{color};text-decoration:none;">WhatsApp</a>')
    reply_addr = s.reply_to or user.email
    if reply_addr:
        contact.append(f'<a href="mailto:{escape(reply_addr)}" style="color:{color};text-decoration:none;">{escape(reply_addr)}</a>')
    sig_lines = [ln for ln in sig_lines if ln.strip().lower() != sender.lower()]
    sig_html = ''.join(f'<div>{_linkify(escape(ln), color)}</div>' for ln in sig_lines)
    role_line = ' · '.join(x for x in (agency, (s.agency_tagline or '').strip()) if x)
    card = ''
    if sender:
        card = (f'<table role="presentation" cellpadding="0" cellspacing="0" border="0" width="100%" style="margin-top:22px;border-top:1px solid #e0dfdc;"><tr>'
                f'<td style="padding-top:18px;vertical-align:top;width:52px;">'
                f'<div style="width:44px;height:44px;border-radius:50%;background:{color};color:#ffffff;font-family:{FONT};font-size:18px;font-weight:700;line-height:44px;text-align:center;">{escape(sender[:1].upper())}</div></td>'
                f'<td style="padding-top:18px;vertical-align:top;font-family:{FONT};font-size:14px;line-height:20px;color:#1d2226;">'
                f'<div style="font-weight:700;font-size:15px;">{escape(sender)}</div>'
                + (f'<div style="color:#56687a;">{escape(role_line)}</div>' if role_line else '')
                + (f'<div style="color:#56687a;margin-top:6px;">{sig_html}</div>' if sig_html else '')
                + (f'<div style="margin-top:6px;">{" &nbsp;·&nbsp; ".join(contact)}</div>' if contact else '')
                + '</td></tr></table>')

    footer_bits = []
    if footer:
        footer_bits.append(_paragraph(footer, '#56687a'))
    address = (getattr(s, 'postal_address', '') or '').strip()
    if address and address not in footer:
        footer_bits.append(_paragraph(address, '#56687a'))
    if unsub:
        footer_bits.append(f'<a href="{escape(unsub)}" style="color:#56687a;text-decoration:underline;">Unsubscribe</a>')
    footer_html = ''.join(f'<div style="margin-top:6px;">{b}</div>' for b in footer_bits)

    pre = escape(re.sub(r'\s+', ' ', ' '.join(paragraphs))[:110])
    return f'''<!DOCTYPE html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<meta name="color-scheme" content="light"><title>{escape(subject)}</title></head>
<body style="margin:0;padding:0;background:#f3f2ef;">
<div style="display:none;max-height:0;overflow:hidden;opacity:0;color:#f3f2ef;">{pre}</div>
<table role="presentation" width="100%" cellpadding="0" cellspacing="0" border="0" style="background:#f3f2ef;"><tr><td align="center" style="padding:24px 12px;">
  <table role="presentation" width="600" cellpadding="0" cellspacing="0" border="0" style="width:100%;max-width:600px;">
    <tr><td style="padding:0 4px;">{header}</td></tr>
    <tr><td style="background:#ffffff;border:1px solid #e0dfdc;border-top:4px solid {color};border-radius:10px;padding:30px 32px 28px 32px;">
      {body_html}
      {buttons_html}
      {card}
    </td></tr>
    <tr><td style="padding:18px 8px 0 8px;font-family:{FONT};font-size:12px;line-height:18px;color:#56687a;text-align:center;">{footer_html}</td></tr>
  </table>
</td></tr></table>
</body></html>'''
