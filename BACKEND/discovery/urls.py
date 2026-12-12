from django.urls import path

from . import views

app_name = 'discovery'

urlpatterns = [
    path('professionals/', views.professional_search, name='professional-search'),
    path('professionals/<int:pk>/', views.professional_detail, name='professional-detail'),
]
