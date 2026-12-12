"""
Tests for the appointment chat: who can read and send, editing and deleting,
grouped notifications, and private photos.
"""

import io
import shutil
import tempfile
from pathlib import Path

from django.conf import settings
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import override_settings
from PIL import Image

from accounts.models import User
from appointments.models import Appointment, AppointmentStatus
from appointments.services import accept_appointment, cancel_appointment
from notifications.models import Notification, NotificationType
from patients.test_dashboard import PASSWORD, PatientDashboardTestCase

from .models import Message

PRIVATE_ROOT = tempfile.mkdtemp(prefix='easydoctor-test-private-')


def png(name='wound.png'):
    buffer = io.BytesIO()
    Image.new('RGB', (8, 8), 'red').save(buffer, 'PNG')
    return SimpleUploadedFile(name, buffer.getvalue(), content_type='image/png')


@override_settings(PRIVATE_MEDIA_ROOT=PRIVATE_ROOT)
class ChatTestCase(PatientDashboardTestCase):
    @classmethod
    def tearDownClass(cls):
        super().tearDownClass()
        shutil.rmtree(PRIVATE_ROOT, ignore_errors=True)

    def setUp(self):
        super().setUp()
        self.pro = self.make_professional('Akello')
        self.appointment = self.book(self.pro)
        self.url = f'/api/appointments/{self.appointment.pk}/chat/'

    def accept(self):
        accept_appointment(self.pro.user, self.appointment)
        self.appointment.refresh_from_db()

    def as_professional(self):
        self.client.force_login(self.pro.user)

    def as_patient(self):
        self.client.force_login(self.patient)

    def send(self, text='Hello', **extra):
        return self.client.post(self.url, {'text': text, **extra})

    def new_message_notifications(self, user):
        return Notification.objects.filter(recipient=user, notification_type=NotificationType.NEW_MESSAGE)


class ChatAccessTests(ChatTestCase):
    def test_no_chat_before_the_professional_accepts(self):
        self.assertEqual(self.client.get(self.url).status_code, 403)
        self.assertEqual(self.send().status_code, 403)
        self.assertFalse(Message.objects.exists())

    def test_patient_and_professional_can_talk_once_accepted(self):
        self.accept()
        self.assertEqual(self.send('Hello doctor').status_code, 201)
        self.as_professional()
        self.assertEqual(self.send('Hello, see you tomorrow').status_code, 201)
        data = self.client.get(self.url).json()
        self.assertTrue(data['can_send'])
        self.assertEqual([m['text'] for m in data['messages']], ['Hello doctor', 'Hello, see you tomorrow'])
        self.assertEqual([m['mine'] for m in data['messages']], [False, True])
        self.assertEqual(data['other']['full_name'], self.patient.get_full_name())

    def test_nobody_else_can_read_or_send(self):
        self.accept()
        self.send('Private')
        outsiders = [
            self.make_patient('other@example.com'),
            self.make_professional('Opio').user,
            self.reviewer,  # an administrator
        ]
        for user in outsiders:
            self.client.force_login(user)
            self.assertEqual(self.client.get(self.url).status_code, 404, user.email)
            self.assertEqual(self.send('Hi').status_code, 404, user.email)
        self.client.logout()
        self.assertEqual(self.client.get(self.url).status_code, 401)
        self.assertEqual(Message.objects.count(), 1)

    def test_completed_visit_is_read_only(self):
        self.accept()
        self.send('Thanks')
        Appointment.objects.filter(pk=self.appointment.pk).update(status=AppointmentStatus.COMPLETED)
        data = self.client.get(self.url).json()
        self.assertFalse(data['can_send'])
        self.assertIn('completed', data['closed_reason'])
        self.assertEqual(len(data['messages']), 1)
        self.assertEqual(self.send('One more').status_code, 403)

    def test_cancelled_after_talking_is_read_only_and_cancelled_before_has_no_chat(self):
        self.accept()
        self.send('Can we move it?')
        cancel_appointment(self.patient, self.appointment, reason='Travelling')
        self.assertEqual(self.client.get(self.url).status_code, 200)
        self.assertEqual(self.send('Hello?').status_code, 403)

        other = self.book(self.make_professional('Opio'))
        cancel_appointment(self.patient, other)
        self.assertEqual(self.client.get(f'/api/appointments/{other.pk}/chat/').status_code, 403)

    def test_empty_message_is_refused(self):
        self.accept()
        response = self.send('   ')
        self.assertEqual(response.status_code, 400)
        self.assertEqual(response.json()['detail'], 'Write a message or add a photo.')


class ChatReadAndNotificationTests(ChatTestCase):
    def test_opening_the_chat_marks_messages_seen(self):
        self.accept()
        self.send('Hello')
        self.assertFalse(self.client.get(self.url).json()['messages'][0]['read'])
        self.as_professional()
        self.client.get(self.url)
        self.as_patient()
        self.assertTrue(self.client.get(self.url).json()['messages'][0]['read'])

    def test_one_notification_per_unread_burst(self):
        self.accept()
        self.send('One')
        self.send('Two')
        self.send('Three')
        notes = self.new_message_notifications(self.pro.user)
        self.assertEqual(notes.count(), 1)
        self.assertEqual(notes.get().title, f'New message from {self.patient.get_full_name()}')
        self.assertIn('One', notes.get().message)

        # Reading the chat marks it read; the next message notifies again.
        self.as_professional()
        self.client.get(self.url)
        self.assertFalse(notes.filter(is_read=False).exists())
        self.as_patient()
        self.send('Four')
        self.assertEqual(notes.count(), 2)
        self.assertFalse(self.new_message_notifications(self.patient).exists())


class EditAndDeleteTests(ChatTestCase):
    def setUp(self):
        super().setUp()
        self.accept()
        self.message_id = self.send('Gate is blue').json()['id']
        self.message_url = f'/api/messages/{self.message_id}/'

    def test_edit_own_message(self):
        response = self.client.patch(self.message_url, {'text': 'Gate is green'}, content_type='application/json')
        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.json()['edited'])
        self.assertEqual(Message.objects.get().text, 'Gate is green')

    def test_cannot_change_someone_elses_message(self):
        self.as_professional()
        self.assertEqual(
            self.client.patch(self.message_url, {'text': 'x'}, content_type='application/json').status_code, 403)
        self.assertEqual(self.client.delete(self.message_url).status_code, 403)
        self.assertEqual(Message.objects.get().text, 'Gate is blue')

    def test_delete_own_message_removes_its_content_for_both(self):
        self.assertEqual(self.client.delete(self.message_url).status_code, 200)
        self.as_professional()
        message = self.client.get(self.url).json()['messages'][0]
        self.assertTrue(message['deleted'])
        self.assertEqual(message['text'], '')

    def test_no_changes_once_the_chat_is_closed(self):
        Appointment.objects.filter(pk=self.appointment.pk).update(status=AppointmentStatus.COMPLETED)
        self.assertEqual(
            self.client.patch(self.message_url, {'text': 'x'}, content_type='application/json').status_code, 403)
        self.assertEqual(self.client.delete(self.message_url).status_code, 403)


class PhotoTests(ChatTestCase):
    def setUp(self):
        super().setUp()
        self.accept()

    def test_photo_is_private_to_the_two_people(self):
        response = self.send('', photo=png())
        self.assertEqual(response.status_code, 201)
        photo_url = response.json()['photo_url']
        message = Message.objects.get()
        # Stored outside the public media folder.
        self.assertTrue(Path(message.photo.path).is_relative_to(Path(PRIVATE_ROOT).resolve()))
        self.assertFalse(str(message.photo.path).startswith(str(settings.MEDIA_ROOT)))
        self.assertNotIn('wound', message.photo.name)  # random file name

        self.assertEqual(self.client.get(photo_url).status_code, 200)
        self.as_professional()
        self.assertEqual(self.client.get(photo_url).status_code, 200)
        self.client.force_login(self.make_patient('other@example.com'))
        self.assertEqual(self.client.get(photo_url).status_code, 404)
        self.client.logout()
        self.assertEqual(self.client.get(photo_url).status_code, 302)  # to the login page

    def test_not_an_image_is_refused(self):
        fake = SimpleUploadedFile('notes.png', b'not really a picture', content_type='image/png')
        self.assertEqual(self.send('', photo=fake).status_code, 400)
        self.assertFalse(Message.objects.exists())

    def test_deleting_removes_the_photo_file(self):
        message_id = self.send('Look', photo=png()).json()['id']
        path = Path(Message.objects.get().photo.path)
        self.assertTrue(path.exists())
        self.client.delete(f'/api/messages/{message_id}/')
        self.assertFalse(path.exists())
        self.assertEqual(self.client.get(f'/messaging/photos/{message_id}/').status_code, 404)


class AppointmentCardLinkTests(ChatTestCase):
    def test_messages_button_once_accepted_with_unread_count(self):
        page = self.client.get('/patient/appointments/')
        self.assertNotContains(page, '/chat/')
        self.accept()
        self.as_professional()
        self.send('See you at 9')
        self.as_patient()
        page = self.client.get('/patient/appointments/')
        self.assertContains(page, f'/patient/appointments/{self.appointment.pk}/chat/')
        self.assertContains(page, '1<span class="visually-hidden"> unread</span>')
        self.as_professional()
        self.assertContains(self.client.get('/professional/appointments/?status=accepted'),
                            f'/professional/appointments/{self.appointment.pk}/chat/')

    def test_react_appointments_api_has_the_chat_link(self):
        def chat():
            items = self.client.get('/api/patient/appointments/').json()['appointments']
            return next(a for a in items if a['id'] == self.appointment.pk)['chat']
        self.assertIsNone(chat())
        self.accept()
        self.as_professional()
        self.send('See you at 9')
        self.as_patient()
        self.assertEqual(chat(), {'url': f'/patient/appointments/{self.appointment.pk}/chat/', 'unread': 1})
