from django.urls import path

from . import views

app_name = 'professionals'

urlpatterns = [
    path('dashboard/', views.dashboard, name='dashboard'),
    # Profile
    path('profile/', views.profile, name='profile'),
    path('profile/password/', views.change_password, name='change-password'),
    path('affiliations/', views.affiliations, name='affiliations'),
    # Services offered
    path('services/', views.services, name='services'),
    path('services/<int:pk>/remove/', views.remove_service, name='remove-service'),
    # Availability
    path('availability/', views.availability, name='availability'),
    path('availability/<int:pk>/edit/', views.edit_slot, name='edit-slot'),
    path('availability/<int:pk>/toggle/', views.toggle_slot, name='toggle-slot'),
    path('availability/<int:pk>/remove/', views.remove_slot, name='remove-slot'),
    # Appointments
    path('appointments/', views.appointments, name='appointments'),
    path('appointments/<int:pk>/accept/', views.accept, name='accept-appointment'),
    path('appointments/<int:pk>/reject/', views.reject, name='reject-appointment'),
    path('appointments/<int:pk>/cancel/', views.cancel, name='cancel-appointment'),
    path('appointments/<int:pk>/complete/', views.complete, name='complete-appointment'),
    # Notifications
    path('notifications/', views.notifications, name='notifications'),
    path('notifications/<int:pk>/read/', views.notification_read, name='notification-read'),
    path('notifications/read-all/', views.notifications_read_all, name='notifications-read-all'),
]
