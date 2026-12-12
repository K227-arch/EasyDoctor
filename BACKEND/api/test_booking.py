"""
Tests for the booking endpoints used by the React pages: a professional's
profile, the booking form and the booking fee waiting page. They reuse the
old pages' code, so these tests check the same rules hold through the API.
"""

from datetime import timedelta
from unittest import mock

from django.test import override_settings
from django.urls import reverse
from django.utils import timezone

from appointments.models import Appointment
from patients.test_dashboard import Title
from payments.models import BookingPayment, PaymentStatus
from payments.tests import COLLECT, GET_TRANSACTION, BookingPaymentTestCase, collect_ok, transaction


class BookingApiTestCase(BookingPaymentTestCase):
    def setUp(self):
        super().setUp()
        self.detail_url = f'/api/patient/professionals/{self.pro.pk}/'
        self.request_url = f'/api/patient/professionals/{self.pro.pk}/request/'

    def payment_url(self, payment):
        return f'/api/patient/payments/{payment.reference}/'

    def post(self, **overrides):
        data = {**self.data(), 'accept_fee': True, **overrides}
        return self.client.post(self.request_url, data, content_type='application/json')

    def waiting_messages(self):
        return [m['text'] for m in self.client.get('/api/auth/me/').json()['messages']]


class ProfessionalDetailApiTests(BookingApiTestCase):
    def test_profile_with_prices_fees_and_open_times(self):
        data = self.client.get(self.detail_url).json()
        self.assertEqual(data['full_name'], self.pro.user.get_full_name())
        self.assertTrue(data['payments_enabled'])
        self.assertEqual(data['booking_fee_percent'], 10)
        services = [s for group in data['service_groups'] for s in group['services']]
        dressing = next(s for s in services if s['name'] == 'Dressing changes')
        self.assertEqual((dressing['price'], dressing['booking_fee']), (40_000, 4_000))
        self.assertIn(self.slot.pk, [slot['id'] for slot in data['slots']])

    def test_never_shows_contact_details(self):
        text = self.client.get(self.detail_url).content.decode()
        self.assertNotIn(self.pro.user.email, text)
        if self.pro.user.phone_number:
            self.assertNotIn(self.pro.user.phone_number, text)

    @override_settings(BOOKING_PAYMENTS_ENABLED=False)
    def test_no_prices_when_payments_are_off(self):
        data = self.client.get(self.detail_url).json()
        self.assertFalse(data['payments_enabled'])
        service = data['service_groups'][0]['services'][0]
        self.assertNotIn('price', service)

    def test_unknown_or_hidden_professional_is_not_found(self):
        self.assertEqual(self.client.get('/api/patient/professionals/999999/').status_code, 404)

    def test_access(self):
        self.client.logout()
        self.assertEqual(self.client.get(self.detail_url).status_code, 401)
        self.client.force_login(self.make_professional('Other', title=Title.NURSE).user)
        self.assertEqual(self.client.get(self.detail_url).status_code, 403)


class AppointmentRequestApiTests(BookingApiTestCase):
    def test_form_with_the_fee_and_the_chosen_time(self):
        data = self.client.get(self.request_url, {'slot': self.slot.pk, 'service': self.service.pk}).json()
        fields = data['form']['fields']
        self.assertEqual(fields['slot']['value'], str(self.slot.pk))
        self.assertEqual(fields['service']['value'], str(self.service.pk))
        self.assertEqual(fields['contact_number']['label'], 'Mobile money number')
        self.assertIn('accept_fee', fields)
        self.assertTrue(data['has_open_slots'])
        self.assertIn('Dressing changes: UGX 40,000 (booking fee UGX 4,000)',
                      [choice['label'] for choice in fields['service']['choices']])

    def test_fee_must_be_acknowledged(self):
        with mock.patch(COLLECT) as collect:
            response = self.post(accept_fee=False)
        self.assertEqual(response.status_code, 400)
        self.assertTrue(response.json()['form']['fields']['accept_fee']['errors'])
        collect.assert_not_called()
        self.assertFalse(BookingPayment.objects.exists())

    def test_submitting_starts_the_payment(self):
        with mock.patch(COLLECT, side_effect=collect_ok) as collect:
            response = self.post()
        payment = BookingPayment.objects.get()
        self.assertEqual(response.json(), {'next_url': reverse('patients:booking-payment', args=[payment.reference])})
        collect.assert_called_once()
        self.assertIsNotNone(payment.fee_terms_accepted_at)
        self.assertFalse(Appointment.objects.exists())

    def test_invalid_time_is_refused_before_any_charge(self):
        other_slot = self.first_slot(self.make_professional('Opio'))
        with mock.patch(COLLECT) as collect:
            response = self.post(slot=other_slot.pk)
        self.assertEqual(response.status_code, 400)
        self.assertTrue(response.json()['form']['fields']['slot']['errors'])
        collect.assert_not_called()

    @override_settings(BOOKING_PAYMENTS_ENABLED=False)
    def test_without_payments_the_request_is_sent_straight_away(self):
        response = self.post(accept_fee=None)
        self.assertEqual(response.json()['next_url'], f"{reverse('patients:appointments')}?status=pending")
        self.assertTrue(Appointment.objects.filter(patient__user=self.patient).exists())
        self.assertTrue(any('Your request has been sent' in text for text in self.waiting_messages()))

    def test_patient_without_profile_is_sent_to_complete_it(self):
        self.client.force_login(self.make_patient('new@example.com', with_profile=False))
        data = self.client.get(self.request_url).json()
        self.assertEqual(data, {'redirect': reverse('patients:profile')})
        self.assertIn('Please complete your profile before managing appointments.', self.waiting_messages())

    def test_needs_the_csrf_token(self):
        from django.test import Client
        client = Client(enforce_csrf_checks=True)
        client.force_login(self.patient)
        response = client.post(self.request_url, {**self.data(), 'accept_fee': True}, content_type='application/json')
        self.assertEqual(response.status_code, 403)
        self.assertFalse(BookingPayment.objects.exists())


class BookingPaymentApiTests(BookingApiTestCase):
    def test_waiting(self):
        payment = self.start()
        with mock.patch(GET_TRANSACTION, return_value=transaction('processing')):
            data = self.client.get(self.payment_url(payment)).json()
        self.assertEqual(data['state'], 'waiting')
        self.assertTrue(0 < data['seconds_left'] <= 60)
        self.assertEqual((data['amount'], data['service_price'], data['fee_percent']), (4_000, 40_000, 10))
        self.assertEqual(data['reference'], payment.display_reference)

    def test_paid_goes_to_appointments_with_a_message(self):
        payment = self.start()
        with mock.patch(GET_TRANSACTION, return_value=transaction('completed')):
            data = self.client.get(self.payment_url(payment)).json()
        self.assertEqual(data['state'], 'paid')
        self.assertEqual(data['next_url'], f"{reverse('patients:appointments')}?status=pending")
        self.assertTrue(Appointment.objects.exists())
        self.assertTrue(any('Payment of UGX 4,000 received' in text for text in self.waiting_messages()))

    def test_not_approved_in_time_goes_back_to_the_form(self):
        payment = self.start()
        BookingPayment.objects.update(created_at=timezone.now() - timedelta(minutes=2))
        with mock.patch(GET_TRANSACTION, return_value=transaction('pending')):
            data = self.client.get(self.payment_url(payment)).json()
        self.assertEqual(data['state'], 'failed')
        self.assertEqual(data['next_url'], f"{self.url}?slot={self.slot.pk}&service={self.service.pk}")
        self.assertEqual(BookingPayment.objects.get().status, PaymentStatus.EXPIRED)
        self.assertIn('Payment failed, so your booking was not made. Please try again.', self.waiting_messages())

    def test_only_the_patients_own_payment(self):
        payment = self.start(patient=self.make_patient('other@example.com'))
        self.assertEqual(self.client.get(self.payment_url(payment)).status_code, 404)
