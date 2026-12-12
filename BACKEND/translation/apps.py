from django.apps import AppConfig


class TranslationConfig(AppConfig):
    default_auto_field = 'django.db.models.BigAutoField'
    name = 'translation'

    def ready(self):
        import sys
        # Only warm the model in the actual server process (runserver, gunicorn, etc.),
        # not during management commands like migrate, shell, or warm_translation_cache,
        # which handle model loading themselves or don't need it at startup.
        if 'runserver' not in sys.argv and 'gunicorn' not in sys.argv[0]:
            return
        import threading
        from translation import engine
        threading.Thread(target=engine._load_model, daemon=True).start()
