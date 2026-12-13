"""
Serve the built React app (client/dist/index.html) from Django.

Only used when REACT_FRONTEND is on (see settings and config/urls.py). Then
the pages already migrated to React (REACT_PAGES) are answered with the React
app instead of the old Django views, and any other URL that Django does not
know is answered with the React app and status 404, so React shows its "not
found" page. /admin/, /api/, /static/ and /media/ are never handed to React.

During development you do not need this: run the Vite dev server instead
(client/README.md), which proxies everything that is not React to Django.
"""

from django.conf import settings
from django.http import HttpResponse
from django.urls import path, re_path
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_safe

# URL paths (without the leading slash) of the pages migrated to React, as
# django.urls.path() patterns (so they may hold converters such as <int:pk>).
# Keep this list in step with client/src/routes.js.
REACT_PAGES = [
    '',  # the home page
    'accounts/login/',
    'patient/appointments/',
    'patient/dashboard/',
    'patient/find-healthcare/',
    'patient/notifications/',
    'patient/professionals/',
    'patient/professionals/<int:pk>/',
    'patient/professionals/<int:pk>/request/',
    'patient/payments/<uuid:reference>/',
    'patient/appointments/<int:pk>/chat/',
    'professional/appointments/<int:pk>/chat/',
    # Administrator dashboard: hospital management
    'administration/hospitals/',
    'administration/hospitals/new/',
    'administration/hospitals/import/',
    'administration/hospitals/<int:pk>/',
]

# Never handed to the React app, even by the catch-all.
RESERVED_PREFIXES = ('admin/', 'api/', 'static/', 'media/')


def _index_html():
    index = settings.REACT_BUILD_DIR / 'index.html'
    try:
        return index.read_text(encoding='utf-8')
    except FileNotFoundError:
        return None


@never_cache
@require_safe
def react_app(request, *, status=200, **url_kwargs):
    # url_kwargs: the page's own URL parts (e.g. pk); React reads them from the URL.
    html = _index_html()
    if html is None:
        return HttpResponse(
            'The React app has not been built. Run "npm run build" in the client folder.',
            status=503, content_type='text/plain; charset=utf-8',
        )
    return HttpResponse(html, status=status)


def react_not_found(request, path=''):
    return react_app(request, status=404)


def react_urlpatterns():
    """Patterns to put before the Django pages (React pages) and after them (catch-all)."""
    reserved = '|'.join(prefix.rstrip('/') for prefix in RESERVED_PREFIXES)
    before = [path(page, react_app) for page in REACT_PAGES]
    after = [re_path(rf'^(?!(?:{reserved})(?:/|$))(?P<path>.*)$', react_not_found)]
    return before, after
