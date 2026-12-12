from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from .permissions import enforce_csrf

ALLOWED_LANGUAGES = {'eng', 'ach', 'lgg', 'lug', 'nyn', 'teo'}


class TranslateView(APIView):
    permission_classes = [IsAuthenticated]

    def get(self, request):
        lang = request.query_params.get('lang', 'eng')
        keys_param = request.query_params.get('keys', '')
        if not keys_param:
            return Response({'translations': {}})
        keys = [k.strip() for k in keys_param.split(',') if k.strip()]
        if lang not in ALLOWED_LANGUAGES:
            lang = 'eng'
        if lang == 'eng':
            return Response({'translations': {k: k for k in keys}})
        from translation.engine import translate
        translations = {k: translate(k, lang) for k in keys}
        return Response({'translations': translations})


class SetLanguageView(APIView):
    permission_classes = [IsAuthenticated]

    def post(self, request):
        enforce_csrf(request)
        lang = request.data.get('preferred_language', '')
        if lang in ALLOWED_LANGUAGES:
            request.user.preferred_language = lang
            request.user.save(update_fields=['preferred_language'])
            return Response({'ok': True})
        return Response({'ok': False, 'error': 'Invalid language'}, status=400)
