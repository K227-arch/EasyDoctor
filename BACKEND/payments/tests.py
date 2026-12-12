"""
Booking payments. MakyPay is never called: payments.makypay is replaced by
fakes, so these tests run offline and never move money.
"""

from datetime import timedelta
from unittest import mock

from django.core.exceptions import ValidationError
from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from appointments.models import Appointment, AppointmentStatus
from notifications.models import Notification
from patients.test_dashboard import PatientDashboardTestCase, service

from . import makypay
from .models import BookingPayment, PaymentStatus
from .services import booking_fee, confirm_payment, refresh_payment, start_booking_payment

COLLECT = 'payments.makypay.collect'
GET_TRANSACTION = 'payments.makypay.get_transaction'


def collect_ok(**kwargs):
    return {'transaction': {'uuid': 'mp-uuid-1', 'reference': kwargs['reference'], 'status': 'processing'}}


def transaction(status):
    return {'transaction': {'uuid': 'mp-uuid-1', 'status': status}}


class BookingFeeTests(TestCase):
    def fee(self, price):
        return booking_fee(mock.Mock(price=price))

    @override_settings(BOOKING_FEE_PERCENT=10)
    def test_fee_is_a_percentage_of_the_price_rounded_up(self):
        self.assertEqual(self.fee(40_000), 4_000)
        self.assertEqual(self.fee(45_005), 4_501)

    @override_settings(BOOKING_FEE_PERCENT=10)
    def test_fee_is_never_below_makypays_minimum(self):
        self.assertEqual(self.fee(2_000), 500)

    def test_service_without_a_price_has_no_fee(self):
        self.assertIsNone(self.fee(None))
        self.assertIsNone(self.fee(0))


@override_settings(BOOKING_PAYMENTS_ENABLED=True, BOOKING_FEE_PERCENT=10)
class BookingPaymentTestCase(PatientDashboardTestCase):
    def setUp(self):
        super().setUp()
        self.service = service('Dressing changes')
        self.service.price = 40_000
        self.service.save()
        self.pro = self.make_professional('Akello')
        self.slot = self.first_slot(self.pro)
        self.url = reverse('patients:request-appointment', args=[self.pro.pk])

    def data(self, **overrides):
        return {
            'service': self.service.pk,
            'slot': self.slot.pk,
            'address': 'Plot 4, Kira Road',
            'district': 'Kampala',
            'contact_number': '0772 123 456',
            'notes': 'Gate is blue.',
            'accept_fee': 'on',
            **overrides,
        }

    def start(self, patient=None):
        with mock.patch(COLLECT, side_effect=collect_ok):
            return start_booking_payment(
                patient or self.patient, professional=self.pro, slot=self.slot, service=self.service,
                address='Plot 4', district='Kampala', contact_number='+256772123456',
                accepted_fee_terms=True,
            )


class BookingFormTests(BookingPaymentTestCase):
    def test_form_shows_the_fee_and_the_non_refundable_notice(self):
        response = self.client.get(self.url)
        self.assertContains(response, 'UGX 40,000 (booking fee UGX 4,000)')
        self.assertContains(response, 'The booking fee is non-refundable.')
        self.assertContains(response, 'Pay booking fee and send request')

    def test_fee_must_be_acknowledged(self):
        with mock.patch(COLLECT) as collect:
            response = self.client.post(self.url, self.data(accept_fee=''))
        self.assertIn('accept_fee', response.context['form'].errors)
        collect.assert_not_called()
        self.assertFalse(BookingPayment.objects.exists())

    def test_submitting_sends_the_prompt_and_makes_no_appointment_yet(self):
        with mock.patch(COLLECT, side_effect=collect_ok) as collect:
            response = self.client.post(self.url, self.data())
        payment = BookingPayment.objects.get()
        self.assertRedirects(
            response, reverse('patients:booking-payment', args=[payment.reference]),
            fetch_redirect_response=False,
        )
        collect.assert_called_once_with(
            reference=str(payment.reference), phone_number='+256772123456', amount=4_000,
            description='EasyDoctor booking fee: Dressing changes', callback_url='',
        )
        self.assertEqual(payment.status, PaymentStatus.PROCESSING)
        self.assertEqual((payment.amount, payment.service_price, payment.fee_percent), (4_000, 40_000, 10))
        self.assertEqual(payment.provider_uuid, 'mp-uuid-1')
        self.assertFalse(Appointment.objects.exists())

    def test_invalid_booking_is_refused_before_any_charge(self):
        other_slot = self.first_slot(self.make_professional('Opio'))
        with mock.patch(COLLECT) as collect:
            response = self.client.post(self.url, self.data(slot=other_slot.pk))
        self.assertIn('slot', response.context['form'].errors)
        collect.assert_not_called()

    def test_unpriced_service_cannot_be_booked(self):
        self.service.price = None
        self.service.save()
        with mock.patch(COLLECT) as collect:
            response = self.client.post(self.url, self.data())
        self.assertIn('service', response.context['form'].errors)
        collect.assert_not_called()

    def test_number_refused_by_makypay_is_shown_on_the_number_field(self):
        error = makypay.MakyPayError('Invalid phone number', 400)
        with mock.patch(COLLECT, side_effect=error):
            response = self.client.post(self.url, self.data())
        self.assertIn('contact_number', response.context['form'].errors)
        payment = BookingPayment.objects.get()
        self.assertEqual(payment.status, PaymentStatus.ERROR)
        self.assertEqual(payment.failure_reason, 'HTTP 400: Invalid phone number')

    def test_account_problems_are_not_shown_to_the_patient(self):
        with mock.patch(COLLECT, side_effect=makypay.MakyPayError('KYC_REQUIRED', 403)):
            response = self.client.post(self.url, self.data())
        self.assertContains(response, 'We could not start the payment just now')
        self.assertNotContains(response, 'KYC')

    def test_acceptance_of_the_non_refundable_fee_is_recorded(self):
        with mock.patch(COLLECT, side_effect=collect_ok):
            self.client.post(self.url, self.data())
        self.assertIsNotNone(BookingPayment.objects.get().fee_terms_accepted_at)

    @override_settings(MAKYPAY_WEBHOOK_URL='https://easydoctor.example/payments/makypay/webhook/')
    def test_webhook_address_is_sent_to_makypay_when_configured(self):
        with mock.patch(COLLECT, side_effect=collect_ok) as collect:
            self.client.post(self.url, self.data())
        self.assertEqual(collect.call_args.kwargs['callback_url'],
                         'https://easydoctor.example/payments/makypay/webhook/')

    def test_recent_prompt_to_the_same_phone_asks_the_patient_to_wait(self):
        with mock.patch(COLLECT, side_effect=makypay.MakyPayError('Too many requests', 429)):
            response = self.client.post(self.url, self.data())
        self.assertContains(response, 'We sent a payment request to this number a moment ago')


@override_settings(BOOKING_PAYMENTS_ENABLED=False)
class PaymentsOffTests(PatientDashboardTestCase):
    def test_without_payments_requests_go_straight_to_the_professional(self):
        pro = self.make_professional('Akello')
        url = reverse('patients:request-appointment', args=[pro.pk])
        response = self.client.get(url)
        self.assertNotIn('accept_fee', response.context['form'].fields)
        with mock.patch(COLLECT) as collect:
            self.client.post(url, {
                'service': service('Dressing changes').pk, 'slot': self.first_slot(pro).pk,
                'address': 'Plot 4', 'district': 'Kampala', 'contact_number': '0712345678',
            })
        collect.assert_not_called()
        self.assertEqual(Appointment.objects.get().status, AppointmentStatus.PENDING)


class PaymentResultTests(BookingPaymentTestCase):
    def refresh(self, payment, status):
        payment.last_checked_at = None
        with mock.patch(GET_TRANSACTION, return_value=transaction(status)):
            return refresh_payment(payment)

    def test_completed_payment_creates_the_appointment_and_notifies_the_professional(self):
        payment = self.refresh(self.start(), 'completed')
        self.assertEqual(payment.status, PaymentStatus.COMPLETED)
        self.assertIsNotNone(payment.paid_at)
        receipt = Notification.objects.get(recipient=self.patient, notification_type='booking_fee_received')
        self.assertIn(payment.display_reference, receipt.message)
        self.assertIn('UGX 4,000', receipt.message)
        appointment = payment.appointment
        self.assertEqual(appointment.status, AppointmentStatus.PENDING)
        self.assertEqual((appointment.slot, appointment.patient.user), (self.slot, self.patient))
        self.assertTrue(Notification.objects.filter(recipient=self.pro.user, appointment=appointment).exists())

    @override_settings(MAKYPAY_SANDBOX_APPROVAL_SECONDS=10)
    def test_sandbox_payment_counts_as_paid_after_a_short_wait(self):
        payment = self.start()
        payment = self.refresh(payment, 'sandbox')
        self.assertEqual(payment.status, PaymentStatus.PROCESSING)  # simulated approval time
        self.assertFalse(Appointment.objects.exists())

        BookingPayment.objects.filter(pk=payment.pk).update(created_at=timezone.now() - timedelta(seconds=11))
        payment.refresh_from_db()
        payment = self.refresh(payment, 'sandbox')
        self.assertEqual(payment.status, PaymentStatus.COMPLETED)
        self.assertIsNotNone(payment.appointment)

    def test_failed_and_cancelled_payments_make_no_appointment(self):
        self.assertEqual(self.refresh(self.start(), 'failed').status, PaymentStatus.FAILED)
        BookingPayment.objects.update(created_at=timezone.now() - timedelta(minutes=30))
        self.assertEqual(self.refresh(self.start(), 'cancelled').status, PaymentStatus.CANCELLED)
        self.assertFalse(Appointment.objects.exists())

    def test_still_processing_keeps_waiting(self):
        payment = self.refresh(self.start(), 'processing')
        self.assertEqual(payment.status, PaymentStatus.PROCESSING)
        self.assertFalse(Appointment.objects.exists())

    def test_confirming_twice_makes_one_appointment(self):
        payment = self.start()
        confirm_payment(payment)
        confirm_payment(payment)
        self.assertEqual(Appointment.objects.count(), 1)

    def test_paid_but_slot_taken_is_flagged_for_an_administrator(self):
        payment = self.start()
        self.book(self.pro, patient=self.make_patient('other@example.com'), slot=self.slot)
        payment = confirm_payment(payment)
        self.assertEqual(payment.status, PaymentStatus.COMPLETED)
        self.assertIsNone(payment.appointment)
        self.assertTrue(payment.needs_attention)
        self.assertIn('already been booked', payment.booking_error)
        # The patient and every administrator are told.
        self.assertTrue(Notification.objects.filter(
            recipient=self.patient, notification_type='payment_needs_attention').exists())
        self.assertTrue(Notification.objects.filter(
            recipient=self.reviewer, notification_type='payment_needs_attention').exists())

    def make_overdue(self, payment, minutes=4):
        BookingPayment.objects.filter(pk=payment.pk).update(created_at=timezone.now() - timedelta(minutes=minutes))
        payment.refresh_from_db()
        return payment

    def test_unapproved_payment_expires_after_one_minute(self):
        payment = self.make_overdue(self.start())
        payment = self.refresh(payment, 'pending')  # MakyPay never gives up by itself
        self.assertEqual(payment.status, PaymentStatus.EXPIRED)
        self.assertFalse(Appointment.objects.exists())

    def test_overdue_payment_expires_even_if_checked_a_moment_ago(self):
        payment = self.make_overdue(self.start())
        BookingPayment.objects.filter(pk=payment.pk).update(last_checked_at=timezone.now())
        payment.refresh_from_db()
        with mock.patch(GET_TRANSACTION) as get_transaction:
            payment = refresh_payment(payment)
        get_transaction.assert_not_called()
        self.assertEqual(payment.status, PaymentStatus.EXPIRED)

    def test_payment_within_one_minute_keeps_waiting(self):
        payment = self.make_overdue(self.start(), minutes=0.5)
        self.assertEqual(self.refresh(payment, 'pending').status, PaymentStatus.PROCESSING)

    def test_expired_payment_releases_the_slot_for_a_new_attempt(self):
        other = self.make_patient('other@example.com')
        self.refresh(self.make_overdue(self.start(patient=other)), 'pending')
        self.assertEqual(self.start().patient.user, self.patient)  # no "someone else is paying"

    def test_late_approval_of_an_expired_payment_still_books(self):
        payment = self.refresh(self.make_overdue(self.start()), 'pending')
        self.assertEqual(payment.status, PaymentStatus.EXPIRED)
        payment = self.refresh(payment, 'completed')
        self.assertEqual(payment.status, PaymentStatus.COMPLETED)
        self.assertIsNotNone(payment.appointment)

    def test_expired_payments_are_not_rechecked_after_a_day(self):
        payment = self.refresh(self.make_overdue(self.start()), 'pending')
        payment = self.make_overdue(payment, minutes=60 * 25)
        payment.last_checked_at = None
        with mock.patch(GET_TRANSACTION) as get_transaction:
            refresh_payment(payment)
        get_transaction.assert_not_called()

    def test_status_is_not_rechecked_within_a_few_seconds(self):
        payment = self.start()
        payment.last_checked_at = timezone.now()
        with mock.patch(GET_TRANSACTION) as get_transaction:
            refresh_payment(payment)
        get_transaction.assert_not_called()


class SlotHoldTests(BookingPaymentTestCase):
    def test_slot_being_paid_for_by_another_patient_is_held(self):
        self.start(patient=self.make_patient('other@example.com'))
        with self.assertRaises(ValidationError) as caught:
            self.start()
        self.assertIn('Someone else is paying', str(caught.exception))

    def test_hold_ends_after_ten_minutes(self):
        self.start(patient=self.make_patient('other@example.com'))
        BookingPayment.objects.update(created_at=timezone.now() - timedelta(minutes=11))
        self.assertEqual(self.start().patient.user, self.patient)

    def test_resubmitting_returns_the_patients_own_waiting_payment(self):
        first = self.start()
        with mock.patch(COLLECT) as collect:
            second = start_booking_payment(
                self.patient, professional=self.pro, slot=self.slot, service=self.service,
                address='Plot 4', district='Kampala', contact_number='+256772123456',
                accepted_fee_terms=True,
            )
        self.assertEqual(first.pk, second.pk)
        collect.assert_not_called()


class WaitingPageTests(BookingPaymentTestCase):
    def test_waiting_page_and_status_endpoint(self):
        payment = self.start()
        page = reverse('patients:booking-payment', args=[payment.reference])
        status = reverse('patients:booking-payment-status', args=[payment.reference])
        with mock.patch(GET_TRANSACTION, return_value=transaction('processing')):
            response = self.client.get(page)
        self.assertContains(response, 'Approve the payment on your phone')
        self.assertContains(response, 'UGX 4,000')
        self.assertContains(response, 'Time left to approve')
        self.assertTrue(0 < response.context['payment_state']['seconds_left'] <= 60)

        BookingPayment.objects.update(last_checked_at=None, created_at=timezone.now() - timedelta(minutes=2))
        with mock.patch(GET_TRANSACTION, return_value=transaction('pending')):
            data = self.client.get(status).json()
        # Not approved within a minute: back to the booking form, choices kept.
        self.assertEqual(data['state'], 'failed')
        self.assertEqual(data['message'], 'Payment failed, so your booking was not made. Please try again.')
        self.assertEqual(data['next_url'], f"{self.url}?slot={self.slot.pk}&service={self.service.pk}")
        form_page = self.client.get(data['next_url'])
        self.assertContains(form_page, 'Payment failed, so your booking was not made.')
        self.assertEqual(form_page.context['form'].initial['slot'], self.slot.pk)
        BookingPayment.objects.update(status=PaymentStatus.PROCESSING, created_at=timezone.now())

    def test_opening_a_failed_payment_goes_back_to_the_booking_form(self):
        payment = self.start()
        BookingPayment.objects.update(status=PaymentStatus.FAILED)
        response = self.client.get(reverse('patients:booking-payment', args=[payment.reference]))
        self.assertRedirects(response, f"{self.url}?slot={self.slot.pk}&service={self.service.pk}",
                             fetch_redirect_response=False)

        BookingPayment.objects.update(last_checked_at=None)
        with mock.patch(GET_TRANSACTION, return_value=transaction('completed')):
            data = self.client.get(status).json()
        self.assertEqual(data['state'], 'paid')
        self.assertEqual(data['next_url'], f"{reverse('patients:appointments')}?status=pending")

    def test_other_patients_cannot_see_a_payment(self):
        payment = self.start()
        self.client.force_login(self.make_patient('other@example.com'))
        for name in ('patients:booking-payment', 'patients:booking-payment-status'):
            self.assertEqual(self.client.get(reverse(name, args=[payment.reference])).status_code, 404)


class MakyPayClientTests(TestCase):
    @override_settings(MAKYPAY_API_KEY='key', MAKYPAY_API_SECRET='secret',
                       MAKYPAY_BASE_URL='https://example.test/api/v1')
    def test_collect_sends_a_form_encoded_request_with_basic_auth(self):
        response = mock.MagicMock()
        response.read.return_value = b'{"status": "success", "data": {"transaction": {"uuid": "u1"}}}'
        response.__enter__.return_value = response
        with mock.patch('urllib.request.urlopen', return_value=response) as urlopen:
            data = makypay.collect(reference='ref-1', phone_number='+256772123456', amount=4000,
                                   description='EasyDoctor booking fee')
        request = urlopen.call_args.args[0]
        self.assertEqual(request.full_url, 'https://example.test/api/v1/collections/collect-money')
        self.assertEqual(request.get_header('Authorization'), 'Basic a2V5OnNlY3JldA==')
        body = request.data.decode()
        for part in ('phone_number=256772123456', 'amount=4000', 'reference=ref-1',
                     'charge_payer=business', 'method=mobile_money'):
            self.assertIn(part, body)
        self.assertEqual(data['transaction']['uuid'], 'u1')


class BackgroundConfirmationTests(BookingPaymentTestCase):
    def test_sync_command_confirms_payments_without_the_page_open(self):
        from io import StringIO
        from django.core.management import call_command

        payment = self.start()
        out = StringIO()
        with mock.patch(GET_TRANSACTION, return_value=transaction('completed')):
            call_command('sync_booking_payments', stdout=out)
        payment.refresh_from_db()
        self.assertIsNotNone(payment.appointment)
        self.assertIn('1 completed', out.getvalue())

    def test_sync_expires_overdue_payments(self):
        payment = self.start()
        BookingPayment.objects.update(created_at=timezone.now() - timedelta(minutes=5))
        with mock.patch(GET_TRANSACTION, return_value=transaction('pending')):
            results = __import__('payments.services', fromlist=['x']).sync_open_payments()
        payment.refresh_from_db()
        self.assertEqual(payment.status, PaymentStatus.EXPIRED)
        self.assertEqual(results, {'expired': 1})

    def test_webhook_triggers_a_verified_recheck(self):
        payment = self.start()
        url = reverse('payments:makypay-webhook')
        body = {'event_type': 'collection.completed',
                'transaction': {'reference': str(payment.reference), 'status': 'completed'}}
        with mock.patch(GET_TRANSACTION, return_value=transaction('completed')) as get_transaction:
            response = self.client.post(url, body, content_type='application/json')
        self.assertEqual(response.status_code, 200)
        get_transaction.assert_called_once()  # the body is never trusted on its own
        payment.refresh_from_db()
        self.assertIsNotNone(payment.appointment)

    def test_forged_webhook_cannot_mark_a_payment_paid(self):
        payment = self.start()
        body = {'transaction': {'reference': str(payment.reference), 'status': 'completed'}}
        with mock.patch(GET_TRANSACTION, return_value=transaction('pending')):
            self.client.post(reverse('payments:makypay-webhook'), body, content_type='application/json')
        payment.refresh_from_db()
        self.assertEqual(payment.status, PaymentStatus.PROCESSING)
        self.assertFalse(Appointment.objects.exists())

    def test_webhook_for_an_unknown_payment_is_acknowledged(self):
        response = self.client.post(reverse('payments:makypay-webhook'), 'not json',
                                    content_type='application/json')
        self.assertEqual(response.status_code, 200)


class ReceiptTests(BookingPaymentTestCase):
    def test_paid_appointment_shows_the_receipt(self):
        payment = confirm_payment(self.start())
        response = self.client.get(reverse('patients:appointments'))
        self.assertContains(response, 'Booking fee paid: UGX 4,000')
        self.assertContains(response, payment.display_reference)


class AdministrationPaymentsTests(BookingPaymentTestCase):
    def setUp(self):
        super().setUp()
        from accounts.models import User

        self.admin = User.objects.create_superuser(
            'boss@example.com', 'x', first_name='A', last_name='Dmin',
        )

    def test_payments_page_lists_payments_and_flags_problems(self):
        ok = confirm_payment(self.start())
        other_slot = self.pro.availability_slots.create(
            date=self.slot.date + timedelta(days=1), start_time=self.slot.start_time, end_time=self.slot.end_time,
        )
        self.slot = other_slot
        unbooked = self.start()
        self.book(self.pro, patient=self.make_patient('other@example.com'), slot=other_slot)
        confirm_payment(unbooked)

        self.client.force_login(self.admin)
        response = self.client.get(reverse('administration:payments'))
        self.assertContains(response, ok.display_reference)
        self.assertContains(response, 'Paid, not booked')
        self.assertEqual(response.context['totals']['needs_attention'], 1)
        self.assertEqual(response.context['totals']['paid_amount'], 8_000)

        attention = self.client.get(reverse('administration:payments'), {'attention': 'yes'})
        self.assertEqual(list(attention.context['page_obj']), [BookingPayment.objects.get(pk=unbooked.pk)])
        found = self.client.get(reverse('administration:payments'), {'q': ok.display_reference})
        self.assertEqual([p.pk for p in found.context['page_obj']], [ok.pk])

    def test_patients_cannot_open_the_payments_page(self):
        self.assertEqual(self.client.get(reverse('administration:payments')).status_code, 403)
