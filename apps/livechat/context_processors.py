from .models import ChatSession


def chat_unread(request):
    """Number of live chats waiting for an answer (shown as a badge in the sidebar)."""
    user = getattr(request, 'user', None)
    if user is None or not user.is_authenticated:
        return {'chat_unread': 0}
    return {'chat_unread': ChatSession.objects.filter(workspace__owner=user, unread_owner__gt=0).count()}
