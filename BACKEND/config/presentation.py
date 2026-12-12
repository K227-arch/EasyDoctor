"""
Presentation-only helpers shared by the public site and the dashboards.
"""

# The Bootstrap Icon shown for each service category, keyed by the category
# name in lower case. A category without an entry (for example a new one
# added in the admin) gets DEFAULT_CATEGORY_ICON.
CATEGORY_ICONS = {
    'elderly care and routine checkups': 'bi-person-hearts',
    'chronic disease follow-up': 'bi-activity',
    'general consultations': 'bi-chat-heart',
    'wound care and dressing': 'bi-bandaid',
    'paediatric care': 'bi-balloon-heart',
    'clinical procedures': 'bi-clipboard2-pulse',
    'post-discharge reviews': 'bi-house-heart',
    'injections': 'bi-capsule-pill',
    'postpartum care': 'bi-heart',
}
DEFAULT_CATEGORY_ICON = 'bi-heart-pulse'


def category_icon(category_name):
    return CATEGORY_ICONS.get(category_name.casefold(), DEFAULT_CATEGORY_ICON)
