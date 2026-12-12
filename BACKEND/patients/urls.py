from django.urls import path

from . import views

app_name = 'patients'

urlpatterns = [
    path('dashboard/', views.dashboard, name='dashboard'),
    path('find-healthcare/', views.find_healthcare, name='find-healthcare'),
    path('professionals/', views.professional_search, name='professionals'),
    path('professionals/<int:pk>/', views.professional_detail, name='professional-detail'),
    path('professionals/<int:pk>/request/', views.request_appointment_view, name='request-appointment'),
    path('payments/<uuid:reference>/', views.booking_payment, name='booking-payment'),
    path('payments/<uuid:reference>/status/', views.booking_payment_status, name='booking-payment-status'),
    path('appointments/', views.appointments, name='appointments'),
    path('appointments/<int:pk>/cancel/', views.cancel_appointment_view, name='cancel-appointment'),
    path('notifications/', views.notifications, name='notifications'),
    path('notifications/<int:pk>/read/', views.notification_read, name='notification-read'),
    path('notifications/read-all/', views.notifications_read_all, name='notifications-read-all'),
    path('profile/', views.profile, name='profile'),
    path('profile/password/', views.change_password, name='change-password'),
]
