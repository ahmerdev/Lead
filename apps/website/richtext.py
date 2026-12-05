"""Rich text for the website: a safe HTML allow-list sanitizer, a template filter and a dashboard editor widget.

Everything the editor produces is cleaned on the server (never trust the browser) and cleaned again when it is shown.
Old plain-text content (paragraphs separated by blank lines) keeps working: it is turned into <p> tags on display.
"""
import re
from html import escape
from html.parser import HTMLParser
from urllib.parse import urlparse

from django import forms
from django.utils.safestring import mark_safe

ALLOWED_TAGS = {'p', 'br', 'strong', 'b', 'em', 'i', 'u', 's', 'ul', 'ol', 'li', 'h2', 'h3', 'h4', 'blockquote', 'a', 'hr'}
VOID_TAGS = {'br', 'hr'}
DROP_CONTENT = {'script', 'style', 'iframe', 'object', 'embed', 'noscript', 'template', 'svg', 'math', 'textarea', 'select', 'option'}
SAFE_SCHEMES = {'http', 'https', 'mailto', 'tel'}
# the browser editor emits these; map them onto the allowed tags
TAG_ALIASES = {'div': 'p', 'h1': 'h2', 'h5': 'h4', 'h6': 'h4', 'strike': 's', 'del': 's'}
TAG_RE = re.compile(r'<\s*/?\s*[a-zA-Z][^>]*>')


def _safe_href(value):
    value = (value or '').strip()
    if not value:
        return ''
    if value.startswith(('#', '/')) and not value.startswith('//'):
        return value
    cleaned = re.sub(r'[\x00-\x20]+', '', value)           # "java\nscript:" tricks
    try:
        parsed = urlparse(cleaned)
    except ValueError:
        return ''
    if parsed.scheme.lower() in SAFE_SCHEMES:
        return value
    if not parsed.scheme and not cleaned.startswith('//') and '.' in cleaned.split('/')[0]:
        return 'https://' + cleaned                          # "example.com" -> https://example.com
    return ''


class _Cleaner(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.out = []
        self.stack = []
        self.skip = 0

    def handle_starttag(self, tag, attrs):
        tag = tag.lower()
        if tag in DROP_CONTENT:
            self.skip += 1
            return
        if self.skip:
            return
        tag = TAG_ALIASES.get(tag, tag)
        if tag not in ALLOWED_TAGS:
            return
        if tag == 'a':
            href = _safe_href(dict(attrs).get('href'))
            if not href:
                return
            ext = href.lower().startswith(('http://', 'https://'))
            extra = ' target="_blank" rel="noopener noreferrer nofollow"' if ext else ''
            self.out.append(f'<a href="{escape(href, quote=True)}"{extra}>')
            self.stack.append('a')
            return
        if tag in VOID_TAGS:
            self.out.append(f'<{tag}>')
            return
        self.out.append(f'<{tag}>')
        self.stack.append(tag)

    def handle_startendtag(self, tag, attrs):
        tag = tag.lower()
        if tag in VOID_TAGS and not self.skip:
            self.out.append(f'<{tag}>')

    def handle_endtag(self, tag):
        tag = tag.lower()
        if tag in DROP_CONTENT:
            self.skip = max(0, self.skip - 1)
            return
        if self.skip:
            return
        tag = TAG_ALIASES.get(tag, tag)
        if tag in self.stack:
            while self.stack:
                top = self.stack.pop()
                self.out.append(f'</{top}>')
                if top == tag:
                    break

    def handle_data(self, data):
        if not self.skip:
            self.out.append(escape(data, quote=False))

    def result(self):
        while self.stack:
            self.out.append(f'</{self.stack.pop()}>')
        return ''.join(self.out)


def looks_like_html(value):
    return bool(TAG_RE.search(value or ''))


def sanitize_html(value):
    """Return allow-listed HTML only (no scripts, styles, event handlers or javascript: links)."""
    cleaner = _Cleaner()
    cleaner.feed(value or '')
    cleaner.close()
    html = cleaner.result()
    html = re.sub(r'<p>(\s|&nbsp;|<br>)*</p>', '', html)     # empty paragraphs the editor leaves behind
    return html.strip()


def plain_to_html(value):
    blocks = [b.strip() for b in re.split(r'\n\s*\n', (value or '').strip()) if b.strip()]
    return ''.join('<p>' + escape(b).replace('\n', '<br>') + '</p>' for b in blocks)


def render_rich(value):
    """Safe HTML for any stored value (rich HTML or old plain text)."""
    value = value or ''
    return sanitize_html(value) if looks_like_html(value) else plain_to_html(value)


def has_text(value):
    return bool(re.sub(r'<[^>]+>|&nbsp;|\s', '', render_rich(value)))


def to_editor_html(value):
    return render_rich(value)


# --------------------------------------------------------------------------------------------
# Dashboard widget
# --------------------------------------------------------------------------------------------
_TOOLS = [
    ('bold', 'B', 'Bold', 'font-weight:800'), ('italic', 'I', 'Italic', 'font-style:italic'),
    ('underline', 'U', 'Underline', 'text-decoration:underline'),
    ('h2', 'H2', 'Heading', ''), ('h3', 'H3', 'Sub-heading', ''), ('p', '¶', 'Normal text', ''),
    ('ul', '• List', 'Bullet list', ''), ('ol', '1. List', 'Numbered list', ''),
    ('quote', '“ ”', 'Quote', ''), ('link', 'Link', 'Add link', ''), ('unlink', 'Unlink', 'Remove link', ''),
    ('clear', 'Clear', 'Clear formatting', ''),
]

_ASSETS = """
<style>
.rte{border:1px solid rgb(203 213 225);border-radius:1rem;overflow:hidden;background:#fff}
.dark .rte{border-color:rgb(30 41 59);background:rgb(2 6 23)}
.rte-bar{display:flex;flex-wrap:wrap;gap:.25rem;padding:.4rem;border-bottom:1px solid rgb(226 232 240);background:rgb(248 250 252)}
.dark .rte-bar{border-color:rgb(30 41 59);background:rgb(15 23 42)}
.rte-bar button{font-size:.72rem;font-weight:700;padding:.3rem .6rem;border-radius:.6rem;border:1px solid transparent;color:rgb(51 65 85);background:transparent;cursor:pointer}
.dark .rte-bar button{color:rgb(203 213 225)}
.rte-bar button:hover{background:rgb(99 102 241);color:#fff}
.rte-area{min-height:11rem;max-height:30rem;overflow:auto;padding:.9rem 1rem;font-size:.9rem;line-height:1.65;outline:none;color:rgb(15 23 42)}
.dark .rte-area{color:rgb(226 232 240)}
.rte-area:focus{box-shadow:inset 0 0 0 2px rgb(99 102 241 / .55)}
.rte-area h2,.rich h2{font-size:1.35rem;font-weight:800;margin:1rem 0 .4rem}
.rte-area h3,.rich h3{font-size:1.12rem;font-weight:700;margin:.9rem 0 .35rem}
.rte-area h4,.rich h4{font-weight:700;margin:.8rem 0 .3rem}
.rte-area p,.rich p{margin:.55rem 0}
.rte-area ul,.rich ul{list-style:disc;padding-left:1.4rem;margin:.55rem 0}
.rte-area ol,.rich ol{list-style:decimal;padding-left:1.4rem;margin:.55rem 0}
.rte-area blockquote,.rich blockquote{border-left:4px solid rgb(99 102 241);padding:.2rem 0 .2rem .9rem;margin:.8rem 0;opacity:.9}
.rte-area a,.rich a{color:rgb(79 70 229);text-decoration:underline}
.rte-hint{font-size:.68rem;padding:.3rem .8rem;color:rgb(100 116 139);border-top:1px solid rgb(226 232 240)}
.dark .rte-hint{border-color:rgb(30 41 59)}
</style>
<script>
(function () {
  if (window.__rteReady) return; window.__rteReady = true;
  function exec(cmd, val) { document.execCommand(cmd, false, val || null); }
  function bind(box) {
    if (box.__bound) return; box.__bound = true;
    var area = box.querySelector('.rte-area'), field = box.querySelector('textarea');
    function sync() { field.value = area.innerHTML; }
    area.addEventListener('input', sync);
    area.addEventListener('blur', sync);
    area.addEventListener('paste', function (e) {            /* paste as plain text: no foreign styling */
      e.preventDefault();
      var t = (e.clipboardData || window.clipboardData).getData('text/plain');
      exec('insertText', t);
    });
    box.querySelector('.rte-bar').addEventListener('mousedown', function (e) { if (e.target.closest('button')) e.preventDefault(); });
    box.querySelector('.rte-bar').addEventListener('click', function (e) {
      var b = e.target.closest('button'); if (!b) return;
      area.focus();
      var c = b.getAttribute('data-cmd');
      if (c === 'bold' || c === 'italic' || c === 'underline') exec(c);
      else if (c === 'h2' || c === 'h3' || c === 'p') exec('formatBlock', c);
      else if (c === 'quote') exec('formatBlock', 'blockquote');
      else if (c === 'ul') exec('insertUnorderedList');
      else if (c === 'ol') exec('insertOrderedList');
      else if (c === 'unlink') exec('unlink');
      else if (c === 'clear') { exec('removeFormat'); exec('formatBlock', 'p'); }
      else if (c === 'link') {
        var url = window.prompt('Link address (https://...)', 'https://');
        if (url && /^(https?:\\/\\/|mailto:|tel:|\\/|#)/i.test(url.trim())) exec('createLink', url.trim());
      }
      sync();
    });
    var form = box.closest('form'); if (form) form.addEventListener('submit', sync);
    sync();
  }
  function init() { document.querySelectorAll('[data-rte]').forEach(bind); }
  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', init); else init();
})();
</script>
"""


class RichTextWidget(forms.Textarea):
    """A small, dependency-free WYSIWYG editor. The real <textarea> is hidden and receives the HTML."""
    is_rich = True

    def render(self, name, value, attrs=None, renderer=None):
        attrs = dict(attrs or {})
        field_id = attrs.get('id') or f'id_{name}'
        html = to_editor_html(value if isinstance(value, str) else (value or ''))
        buttons = ''.join(
            f'<button type="button" data-cmd="{cmd}" title="{title}" style="{style}">{label}</button>'
            for cmd, label, title, style in _TOOLS)
        min_h = 8 + 1.6 * int(self.attrs.get('rows', 7) or 7)
        textarea = (f'<textarea name="{escape(name)}" id="{escape(field_id)}" hidden>'
                    f'{escape(html)}</textarea>')
        out = (f'<div class="rte" data-rte><div class="rte-bar">{buttons}</div>'
               f'<div class="rte-area" contenteditable="true" role="textbox" aria-multiline="true" '
               f'aria-label="{escape(str(attrs.get("aria-label", name)))}" style="min-height:{min_h:.0f}rem">{html}</div>'
               f'{textarea}<div class="rte-hint">Select text and use the buttons above. Pasted text is cleaned automatically.</div></div>')
        return mark_safe(out + _ASSETS_ONCE(self))


def _ASSETS_ONCE(widget):
    # The assets are tiny; the JS guards itself with window.__rteReady so repeating the block is harmless.
    return _ASSETS


class RichTextFormMixin:
    """Add `rich_fields = [...]` to a ModelForm: those fields get the editor and are sanitized on save."""
    rich_fields = ()

    def _setup_rich(self):
        for name in self.rich_fields:
            if name in self.fields:
                rows = self.fields[name].widget.attrs.get('rows', 7)
                self.fields[name].widget = RichTextWidget(attrs={'rows': rows})
                self.fields[name].help_text = 'Use the toolbar for headings, bold, lists, quotes and links.'

    def clean(self):
        data = super().clean()
        for name in self.rich_fields:
            if name in data and isinstance(data[name], str):
                data[name] = sanitize_html(data[name]) if looks_like_html(data[name]) else data[name]
        return data
