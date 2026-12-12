from django.urls import path

from . import auth_views, patient_views

app_name = 'api'

urlpatterns = [
    path('auth/me/', auth_views.MeView.as_view(), name='me'),
    path('auth/login/', auth_views.LoginView.as_view(), name='login'),
    path('auth/logout/', auth_views.LogoutView.as_view(), name='logout'),
    path('patient/professionals/', patient_views.ProfessionalSearchView.as_view(),
         name='patient-professionals'),
]
