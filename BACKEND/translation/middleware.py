class LanguageTranslationMiddleware:
    """Attach the authenticated user's preferred_language to the request."""

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        lang = 'eng'
        if request.user.is_authenticated:
            lang = getattr(request.user, 'preferred_language', 'eng') or 'eng'
        request.translation_language = lang
        return self.get_response(request)
