from django.apps import AppConfig


class VerificationConfig(AppConfig):
    name = 'verification'

    def ready(self):
        from . import signals  # noqa: F401  (connects the signal handlers)
