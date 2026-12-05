"""Public chat API (used by the website bubble) and the dashboard inbox."""
import json
import uuid

from django.contrib.auth.decorators import login_required
from django.db.models import Count
from django.http import Http404, JsonResponse
from django.shortcuts import get_object_or_404, render
from django.utils import timezone
from django.views.decorators.cache import never_cache
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_GET, require_POST

from apps.accounts.models import Workspace
from apps.portfolio.views import _workspace
from apps.website import security
from apps.website.models import SiteSettings

from . import services
from .models import ChatMessage, ChatSession


# ------------------------------------------------------------------------------------------------ public
def _json_body(request):
    if 'application/json' not in (request.content_type or ''):
        return None
    try:
        data = json.loads(request.body[:5000] or b'{}')
    except ValueError:
        return None
    return data if isinstance(data, dict) else None


def _site(slug, request=None):
    workspace = get_object_or_404(Workspace, slug=slug)
    site = SiteSettings.objects.filter(workspace=workspace).first()
    if site is None or not site.chat_enabled:
        raise Http404('Chat is not available.')
    owner_preview = request is not None and request.user.is_authenticated and request.user.pk == workspace.owner_id
    if not (site.is_published or owner_preview):
        raise Http404('Chat is not available.')
    return workspace, site


def _session(workspace, token):
    try:
        return ChatSession.objects.get(workspace=workspace, token=uuid.UUID(str(token)))
    except (ValueError, ChatSession.DoesNotExist):
        return None


@csrf_exempt            # anonymous visitors, no cookies used: the unguessable session token is the credential
@require_POST
def public_start(request, slug):
    workspace, _site_obj = _site(slug, request)
    data = _json_body(request)
    if data is None:
        return JsonResponse({'error': 'Bad request.'}, status=400)
    if data.get('nickname'):                                   # honeypot
        return JsonResponse({'token': str(uuid.uuid4()), 'messages': []})
    text = services.clean_text(data.get('message'))
    email = services.clean_email(data.get('email'))
    if not text:
        return JsonResponse({'error': 'Please type a message.'}, status=400)
    if email is None:
        return JsonResponse({'error': 'That email address does not look right.'}, status=400)
    ip = security.client_ip(request)
    if not security.hit(f'chat-start:{ip}', 6, 3600):
        return JsonResponse({'error': 'Too many chats from your network. Please use the contact form.'}, status=429)
    session = services.start_session(workspace, str(data.get('name') or ''), email, text, page=str(data.get('page') or ''),
                                     ip_hash=security.ip_hash(ip))
    return JsonResponse({'token': str(session.token), 'messages': [services.serialise(m) for m in session.messages.all()]})


@csrf_exempt
@require_POST
def public_send(request, slug):
    workspace, _site_obj = _site(slug, request)
    data = _json_body(request)
    session = _session(workspace, (data or {}).get('token'))
    if data is None or session is None:
        return JsonResponse({'error': 'Chat not found. Please start again.'}, status=404)
    text = services.clean_text(data.get('message'))
    if not text:
        return JsonResponse({'error': 'Please type a message.'}, status=400)
    if not security.hit(f'chat-msg:{session.token}', 30, 3600):
        return JsonResponse({'error': 'You are sending messages very quickly. Please wait a moment.'}, status=429)
    email = services.clean_email(data.get('email'))
    if email and not session.visitor_email:
        session.visitor_email = email
        session.save(update_fields=['visitor_email'])
    msg = services.add_visitor_message(session, text)
    services.attach_lead(session)
    return JsonResponse({'message': services.serialise(msg)})


@never_cache
@require_GET
def public_poll(request, slug):
    workspace, _site_obj = _site(slug, request)
    session = _session(workspace, request.GET.get('token'))
    if session is None:
        return JsonResponse({'error': 'Chat not found.'}, status=404)
    try:
        after = int(request.GET.get('after', 0))
    except ValueError:
        after = 0
    if not security.hit(f'chat-poll:{session.token}', 400, 3600):
        return JsonResponse({'error': 'Slow down.'}, status=429)
    msgs = session.messages.filter(id__gt=after)
    return JsonResponse({'messages': [services.serialise(m) for m in msgs], 'closed': session.status == 'CLOSED'})


# ------------------------------------------------------------------------------------------------ dashboard
@login_required
def inbox_view(request):
    ws = _workspace(request)
    return render(request, 'livechat/inbox.html', {'has_site': SiteSettings.objects.filter(workspace=ws).exists()})


def _own(request, pk):
    return get_object_or_404(ChatSession, pk=pk, workspace__owner=request.user)


@login_required
@never_cache
def api_sessions(request):
    qs = ChatSession.objects.filter(workspace__owner=request.user).select_related('lead').annotate(msg_count=Count('messages'))[:100]
    out = []
    for s in qs:
        last = s.messages.last()
        out.append({'id': s.id, 'name': s.display_name, 'email': s.visitor_email, 'status': s.status, 'unread': s.unread_owner,
                    'last': (last.text[:70] if last else ''), 'last_who': (last.sender.lower() if last else ''),
                    'at': timezone.localtime(s.last_message_at).strftime('%d %b %H:%M'), 'count': s.msg_count,
                    'lead': s.lead_id})
    return JsonResponse({'sessions': out, 'unread': sum(x['unread'] for x in out)})


@login_required
@never_cache
def api_messages(request, pk):
    session = _own(request, pk)
    try:
        after = int(request.GET.get('after', 0))
    except ValueError:
        after = 0
    msgs = session.messages.filter(id__gt=after)
    if session.unread_owner:
        ChatSession.objects.filter(pk=session.pk).update(unread_owner=0)
    return JsonResponse({'messages': [services.serialise(m) for m in msgs], 'status': session.status,
                         'name': session.display_name, 'email': session.visitor_email, 'page': session.page, 'lead': session.lead_id,
                         'started': timezone.localtime(session.created_at).strftime('%d %b %Y, %H:%M')})


@login_required
@require_POST
def api_reply(request, pk):
    session = _own(request, pk)
    data = _json_body(request) or {}
    text = services.clean_text(data.get('message'))
    if not text:
        return JsonResponse({'error': 'Type a message first.'}, status=400)
    msg = services.add_owner_message(session, text)
    return JsonResponse({'message': services.serialise(msg)})


@login_required
@require_POST
def api_status(request, pk):
    session = _own(request, pk)
    session.status = 'CLOSED' if session.status == 'OPEN' else 'OPEN'
    session.save(update_fields=['status'])
    return JsonResponse({'status': session.status})


@login_required
@require_POST
def api_delete(request, pk):
    """Delete one conversation and its messages. A lead created from it is kept."""
    session = _own(request, pk)
    session.delete()
    return JsonResponse({'deleted': 1})


@login_required
@require_POST
def api_clear_closed(request):
    """Delete every closed conversation of this owner."""
    deleted, _ = ChatSession.objects.filter(workspace__owner=request.user, status='CLOSED').delete()
    count = ChatSession.objects.filter(workspace__owner=request.user).count()
    return JsonResponse({'deleted_rows': deleted, 'remaining': count})
