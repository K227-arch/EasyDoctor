"""
URL configuration for config project.

The `urlpatterns` list routes URLs to views. For more information please see:
    https://docs.djangoproject.com/en/6.1/topics/http/urls/
Examples:
Function views
    1. Add an import:  from my_app import views
    2. Add a URL to urlpatterns:  path('', views.home, name='home')
Class-based views
    1. Add an import:  from other_app.views import Home
    2. Add a URL to urlpatterns:  path('', Home.as_view(), name='home')
Including another URLconf
    1. Import the include() function: from django.urls import include, path
    2. Add a URL to urlpatterns:  path('blog/', include('blog.urls'))
"""
from django.conf import settings
from django.conf.urls.static import static
from django.contrib import admin
from django.urls import include, path

from . import views

urlpatterns = [
    # Public landing page.
    path('', views.home, name='home'),
    path('admin/', admin.site.urls),
    # Registration, login, logout and password reset.
    path('accounts/', include('accounts.urls')),
    # Role-specific dashboards.
    path('patient/', include('patients.urls')),
    path('professional/', include('professionals.urls')),
    path('administration/', include('administration.urls')),
    path('payments/', include('payments.urls')),
    path('messaging/', include('messaging.urls')),
    # Read-only JSON search for patients (no frontend pages yet).
    path('api/discovery/', include('discovery.urls')),
    # JSON API for the React frontend (client/), session login + CSRF.
    path('api/', include('api.urls')),
    # Chatbot endpoint.
    path('chatbot/', include('chatbot.urls')),
]

# Serve uploaded media from the dev server only (does nothing when DEBUG is off).
urlpatterns += static(settings.MEDIA_URL, document_root=settings.MEDIA_ROOT)

# The built React app, only when REACT_FRONTEND is on (off by default, so the
# old Django pages keep answering every URL until a React page is confirmed).
if settings.REACT_FRONTEND:
    from .spa import react_urlpatterns

    react_pages, react_catch_all = react_urlpatterns()
    urlpatterns = react_pages + urlpatterns + react_catch_all
