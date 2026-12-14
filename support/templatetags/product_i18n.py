from django import template

from support.i18n import text

register = template.Library()


@register.simple_tag(takes_context=True)
def tr(context, source):
    return text(source, context["locale_catalog"]["language"])
