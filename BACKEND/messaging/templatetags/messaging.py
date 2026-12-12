from django import template

from messaging.services import can_read, chat_url, unread_messages

register = template.Library()


@register.inclusion_tag('partials/_chat_link.html')
def chat_link(appointment, user):
    """A "Messages" button for an appointment card, with the unread count; nothing when there is no chat."""
    if not can_read(appointment):
        return {'show': False}
    return {
        'show': True,
        'url': chat_url(appointment, user),
        'unread': unread_messages(user, appointment),
    }
