from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView


class ChatView(APIView):
    permission_classes = [IsAuthenticated]

    def post(self, request):
        return Response({'answer': 'I am here to help! (chatbot not yet configured)'})
