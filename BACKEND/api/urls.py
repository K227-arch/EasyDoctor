from django.urls import path

from . import auth_views, booking_views, catalogue_views, chat_views, patient_views

app_name = 'api'

urlpatterns = [
    path('auth/me/', auth_views.MeView.as_view(), name='me'),
    path('auth/login/', auth_views.LoginView.as_view(), name='login'),
    path('auth/logout/', auth_views.LogoutView.as_view(), name='logout'),
    path('service-categories/', catalogue_views.ServiceCategoriesView.as_view(), name='service-categories'),
    path('patient/dashboard/', patient_views.DashboardView.as_view(), name='patient-dashboard'),
    path('patient/notifications/', patient_views.NotificationsView.as_view(), name='patient-notifications'),
    path('patient/professionals/', patient_views.ProfessionalSearchView.as_view(),
         name='patient-professionals'),
    path('patient/professionals/<int:pk>/', booking_views.ProfessionalDetailView.as_view(),
         name='patient-professional'),
    path('patient/professionals/<int:pk>/request/', booking_views.AppointmentRequestView.as_view(),
         name='patient-request-appointment'),
    path('patient/payments/<uuid:reference>/', booking_views.BookingPaymentView.as_view(),
         name='patient-booking-payment'),
    path('appointments/<int:pk>/chat/', chat_views.ChatView.as_view(), name='appointment-chat'),
    path('messages/<int:pk>/', chat_views.MessageView.as_view(), name='message'),
]
