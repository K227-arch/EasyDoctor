from django.urls import path

from . import views

app_name = 'accounts'

urlpatterns = [
    path('register/', views.register, name='register'),
    path('register/patient/', views.register_patient, name='register-patient'),
    path('register/professional/', views.register_professional, name='register-professional'),
    path('login/', views.LoginView.as_view(), name='login'),
    path('logout/', views.LogoutView.as_view(), name='logout'),
    path('dashboard/', views.dashboard, name='dashboard'),
    path('password-reset/', views.PasswordResetView.as_view(), name='password-reset'),
    path('password-reset/sent/', views.PasswordResetDoneView.as_view(), name='password-reset-done'),
    path('password-reset/complete/', views.PasswordResetCompleteView.as_view(), name='password-reset-complete'),
    path(
        'password-reset/<uidb64>/<token>/',
        views.PasswordResetConfirmView.as_view(),
        name='password-reset-confirm',
    ),
    path('set-language/', views.set_language, name='set-language'),
]
