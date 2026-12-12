from django.urls import path

from . import views

app_name = 'administration'

urlpatterns = [
    path('', views.dashboard, name='dashboard'),
    # Users
    path('users/', views.users, name='users'),
    path('users/<int:pk>/', views.user_detail, name='user-detail'),
    path('users/<int:pk>/status/', views.user_set_active, name='user-set-active'),
    # Professional verification
    path('verification/', views.verifications, name='verifications'),
    path('verification/<int:pk>/', views.verification_detail, name='verification-detail'),
    path('verification/professional/<int:professional_pk>/new-check/',
         views.verification_new_check, name='verification-new-check'),
    # Hospitals and affiliations
    path('hospitals/', views.hospitals, name='hospitals'),
    path('hospitals/<int:pk>/', views.hospital_detail, name='hospital-detail'),
    path('hospitals/<int:pk>/review/', views.hospital_review, name='hospital-review'),
    path('affiliations/', views.affiliations, name='affiliations'),
    path('affiliations/<int:pk>/review/', views.affiliation_review, name='affiliation-review'),
    # Service catalogue
    path('services/', views.services, name='services'),
    path('services/categories/<int:pk>/status/', views.category_set_active, name='category-set-active'),
    path('services/<int:pk>/status/', views.service_set_active, name='service-set-active'),
    # Appointments
    path('appointments/', views.appointments, name='appointments'),
    path('appointments/<int:pk>/', views.appointment_detail, name='appointment-detail'),
    path('appointments/<int:pk>/cancel/', views.appointment_cancel, name='appointment-cancel'),
    # Booking payments (read-only)
    path('payments/', views.payments, name='payments'),
    # Notifications (read-only) and reports
    path('notifications/', views.notifications, name='notifications'),
    path('reports/', views.reports, name='reports'),
]
