from django.apps import AppConfig


class TranslationConfig(AppConfig):
    default_auto_field = 'django.db.models.BigAutoField'
    name = 'translation'

    def ready(self):
        import threading
        from translation import engine
        threading.Thread(target=engine._load_model, daemon=True).start()
