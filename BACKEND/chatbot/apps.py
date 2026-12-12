from django.apps import AppConfig


class ChatbotConfig(AppConfig):
    default_auto_field = 'django.db.models.BigAutoField'
    name = 'chatbot'

    def ready(self):
        import sys
        # Only warm the model in the actual server process (runserver, gunicorn),
        # not during management commands like migrate or shell.
        if 'runserver' not in sys.argv and 'gunicorn' not in sys.argv[0]:
            return
        import threading
        from chatbot import engine
        threading.Thread(target=engine._load_model, daemon=True).start()
