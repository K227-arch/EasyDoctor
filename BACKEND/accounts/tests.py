from django.contrib.auth import authenticate, get_user_model
from django.core.exceptions import ValidationError
from django.test import TestCase

User = get_user_model()

USER_DATA = {'first_name': 'Jane', 'last_name': 'Doe'}


class UserModelTests(TestCase):
    def test_custom_user_model_is_active(self):
        self.assertEqual(User._meta.label, 'accounts.User')
        self.assertEqual(User.USERNAME_FIELD, 'email')
        self.assertFalse(hasattr(User(), 'username') and User().username)

    def test_create_user(self):
        user = User.objects.create_user('Jane.Doe@Example.COM', 'S3cure-pass!', **USER_DATA)
        self.assertEqual(user.email, 'jane.doe@example.com')
        self.assertEqual(user.role, User.Role.PATIENT)
        self.assertTrue(user.is_active)
        self.assertFalse(user.is_staff)
        self.assertFalse(user.is_superuser)
        self.assertIsNotNone(user.date_joined)
        self.assertIsNotNone(user.updated_at)

    def test_password_is_hashed(self):
        user = User.objects.create_user('jane@example.com', 'S3cure-pass!', **USER_DATA)
        self.assertNotEqual(user.password, 'S3cure-pass!')
        self.assertTrue(user.password.startswith('pbkdf2_sha256$'))
        self.assertTrue(user.check_password('S3cure-pass!'))

    def test_email_is_required(self):
        with self.assertRaises(ValueError):
            User.objects.create_user('', 'S3cure-pass!', **USER_DATA)

    def test_email_unique_ignoring_case(self):
        User.objects.create_user('jane@example.com', 'S3cure-pass!', **USER_DATA)
        with self.assertRaises(ValidationError):
            User.objects.create_user('JANE@example.com', 'S3cure-pass!', **USER_DATA)

    def test_invalid_email_rejected(self):
        with self.assertRaises(ValidationError):
            User.objects.create_user('not-an-email', 'S3cure-pass!', **USER_DATA)

    def test_phone_number_validation(self):
        user = User.objects.create_user(
            'jane@example.com', 'S3cure-pass!', phone_number='+256712345678', **USER_DATA
        )
        self.assertEqual(user.phone_number, '+256712345678')
        with self.assertRaises(ValidationError):
            User.objects.create_user(
                'john@example.com', 'S3cure-pass!', phone_number='0712 345 678', **USER_DATA
            )

    def test_roles(self):
        pro = User.objects.create_user(
            'doc@example.com', 'S3cure-pass!',
            role=User.Role.HEALTHCARE_PROFESSIONAL, **USER_DATA
        )
        self.assertTrue(pro.is_healthcare_professional)
        self.assertFalse(pro.is_patient)
        with self.assertRaises(ValidationError):
            User.objects.create_user('x@example.com', 'S3cure-pass!', role='surgeon', **USER_DATA)

    def test_create_superuser(self):
        admin = User.objects.create_superuser('admin@example.com', 'S3cure-pass!', **USER_DATA)
        self.assertTrue(admin.is_staff)
        self.assertTrue(admin.is_superuser)
        self.assertEqual(admin.role, User.Role.ADMINISTRATOR)


class EmailAuthenticationTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user('jane@example.com', 'S3cure-pass!', **USER_DATA)

    def test_login_with_email(self):
        self.assertEqual(authenticate(email='jane@example.com', password='S3cure-pass!'), self.user)

    def test_login_email_is_case_insensitive(self):
        self.assertEqual(authenticate(email='JANE@Example.com', password='S3cure-pass!'), self.user)

    def test_wrong_password_rejected(self):
        self.assertIsNone(authenticate(email='jane@example.com', password='wrong'))

    def test_inactive_user_cannot_log_in(self):
        self.user.is_active = False
        self.user.save()
        self.assertIsNone(authenticate(email='jane@example.com', password='S3cure-pass!'))

    def test_admin_login_page_accepts_email(self):
        User.objects.create_superuser('admin@example.com', 'S3cure-pass!', **USER_DATA)
        self.assertTrue(self.client.login(email='admin@example.com', password='S3cure-pass!'))
        self.assertEqual(self.client.get('/admin/accounts/user/').status_code, 200)
        self.assertEqual(self.client.get('/admin/accounts/user/add/').status_code, 200)
        self.assertEqual(self.client.get('/admin/accounts/user/?q=jane&role=patient').status_code, 200)
