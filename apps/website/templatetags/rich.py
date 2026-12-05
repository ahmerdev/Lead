from django import template
from django.utils.safestring import mark_safe

from apps.website.richtext import render_rich

register = template.Library()


@register.filter(name='rich')
def rich(value):
    """{{ text|rich }} - safe HTML for rich or old plain-text content."""
    return mark_safe(render_rich(value))
