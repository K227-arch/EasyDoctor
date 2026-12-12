from django.urls import path

from . import views

app_name = 'payments'

urlpatterns = [
    path('makypay/webhook/', views.makypay_webhook, name='makypay-webhook'),
]
