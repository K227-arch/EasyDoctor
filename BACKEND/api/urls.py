from django.urls import path

from . import (
    admin_hospital_views as hospitals, auth_views, booking_views, catalogue_views, chat_views,
    chatbot_views, patient_views, translation_views,
)

app_name = 'api'

urlpatterns = [
    path('auth/me/', auth_views.MeView.as_view(), name='me'),
    path('auth/login/', auth_views.LoginView.as_view(), name='login'),
    path('auth/logout/', auth_views.LogoutView.as_view(), name='logout'),
    path('service-categories/', catalogue_views.ServiceCategoriesView.as_view(), name='service-categories'),
    path('patient/appointments/', patient_views.AppointmentsView.as_view(), name='patient-appointments'),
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
    # Administrator dashboard: hospital management
    path('administration/hospitals/', hospitals.HospitalListView.as_view(), name='admin-hospitals'),
    path('administration/hospitals/form/', hospitals.HospitalFormView.as_view(), name='admin-hospital-form'),
    path('administration/hospitals/<int:pk>/', hospitals.HospitalDetailView.as_view(), name='admin-hospital'),
    path('administration/hospitals/<int:pk>/review/', hospitals.HospitalReviewView.as_view(),
         name='admin-hospital-review'),
    path('administration/hospitals/import/preview/', hospitals.HospitalImportPreviewView.as_view(),
         name='admin-hospital-import-preview'),
    path('administration/hospitals/import/', hospitals.HospitalImportView.as_view(),
         name='admin-hospital-import'),
    path('administration/hospitals/import/template/', hospitals.HospitalImportTemplateView.as_view(),
         name='admin-hospital-import-template'),
    path('translate/', translation_views.TranslateView.as_view(), name='translate'),
    path('accounts/set-language/', translation_views.SetLanguageView.as_view(), name='set-language'),
    path('chat/', chatbot_views.ChatView.as_view(), name='chat'),
]
