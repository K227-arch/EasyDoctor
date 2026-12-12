from django import template
from translation.engine import translate

register = template.Library()


@register.simple_tag(takes_context=True)
def translate_ui(context, text):
    """Translate *text* into the current user's preferred language."""
    request = context.get('request')
    lang = getattr(request, 'translation_language', 'eng') if request else 'eng'
    return translate(text, lang)
