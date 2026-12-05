from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.http import JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.http import require_POST

from apps.accounts.services import base_public_url
from apps.portfolio.views import _workspace

from . import meta, services
from .forms import AdForm, ConnectionForm, PostForm
from .models import AdCampaign, MetaConnection, SocialPost


def _own_post(request, pk):
    return get_object_or_404(SocialPost, pk=pk, workspace__owner=request.user)


def _own_ad(request, pk):
    return get_object_or_404(AdCampaign, pk=pk, workspace__owner=request.user)


# ------------------------------------------------------------------------------------------ connection
def process_connection(request, ws):
    """Shared by Settings > Social Media and the old /social/connection/ address.

    Handles the form actions "save", "test" and "disconnect".
    Returns (form, conn, checks, done): done=True means the caller should redirect (a message is already queued).
    """
    conn = MetaConnection.objects.filter(workspace=ws).first() or MetaConnection(workspace=ws)
    checks = None
    if request.method != 'POST':
        return ConnectionForm(instance=conn), conn, checks, False

    action = request.POST.get('action', 'save')
    if action == 'disconnect':
        if conn.pk:
            conn.access_token_enc = ''
            conn.last_check_ok = None
            conn.last_check_message = ''
            conn.last_checked_at = None
            conn.save()
        messages.success(request, 'Disconnected. The saved access token was removed (your Page and account IDs are kept).')
        return ConnectionForm(instance=conn), conn, checks, True

    form = ConnectionForm(request.POST, instance=conn)
    if form.is_valid():
        conn = form.save(commit=False)
        conn.workspace = ws
        conn.save()
        if action == 'test':
            if not conn.access_token_enc:
                messages.error(request, 'Add an access token first.')
            else:
                checks = meta.check_connection(conn)
                conn.last_check_ok = all(ok for _, ok, _ in checks)
                conn.last_check_message = ' | '.join(f'{label}: {msg}' for label, _, msg in checks)[:300]
                conn.last_checked_at = timezone.now()
                conn.save()
        else:
            messages.success(request, 'Social media connection saved.')
            return form, conn, checks, True
    return form, conn, checks, False


@login_required
def connection_view(request):
    """The connection form now lives in Settings > Social Media. Old links and bookmarks land there."""
    if request.method == 'POST':
        from apps.accounts.views import settings_view   # late import: accounts.views imports this module
        request.POST = request.POST.copy()
        request.POST['section'] = 'social'
        return settings_view(request)
    return redirect(f"{reverse('accounts:settings')}?tab=social")


# ------------------------------------------------------------------------------------------ posts
@login_required
def posts_view(request):
    ws = _workspace(request)
    conn = services.get_connection(ws)
    return render(request, 'social/posts.html', {
        'posts': SocialPost.objects.filter(workspace=ws)[:100], 'active': 'posts',
        'connected': bool(conn and conn.ready_for_posts),
    })


def _save_post(request, ws, post=None):
    form = PostForm(request.POST or None, request.FILES or None, instance=post)
    if request.method == 'POST' and form.is_valid():
        obj = form.save(commit=False)
        obj.workspace = ws
        action = request.POST.get('action', 'draft')
        if action == 'now':
            obj.status = 'DRAFT'
        elif action == 'schedule' or (obj.scheduled_at and action != 'draft'):
            if not obj.scheduled_at:
                form.add_error('scheduled_at', 'Pick a date and time to schedule.')
                return form, None, action
            obj.status = 'SCHEDULED'
        else:
            obj.status = 'DRAFT'
        obj.error = ''
        obj.save()
        return form, obj, action
    return form, None, None


@login_required
def post_create_view(request):
    ws = _workspace(request)
    form, obj, action = _save_post(request, ws)
    if obj:
        return _after_post(request, obj, action)
    initial_text = request.GET.get('text', '')
    if initial_text and request.method != 'POST':
        form.initial['text'] = initial_text[:2200]
    return render(request, 'social/post_form.html', {'form': form, 'title': 'New post', 'active': 'posts', 'ideas_url': 'social:ideas'})


@login_required
def post_edit_view(request, pk):
    post = _own_post(request, pk)
    if not post.editable:
        messages.error(request, 'This post is already published and cannot be edited.')
        return redirect('social:posts')
    ws = _workspace(request)
    form, obj, action = _save_post(request, ws, post)
    if obj:
        return _after_post(request, obj, action)
    return render(request, 'social/post_form.html', {'form': form, 'title': 'Edit post', 'active': 'posts', 'post': post})


def _after_post(request, obj, action):
    if action == 'now':
        status = services.publish_post(obj)
        if status == 'PUBLISHED':
            messages.success(request, f"Published to {' and '.join(obj.platforms)}.")
        elif status == 'PARTIAL':
            messages.warning(request, f'Published on one platform only. {obj.error}')
        else:
            messages.error(request, f'Could not publish: {obj.error}')
    elif obj.status == 'SCHEDULED':
        messages.success(request, f'Scheduled for {timezone.localtime(obj.scheduled_at):%d %b %Y, %H:%M}.')
    else:
        messages.success(request, 'Draft saved.')
    return redirect('social:posts')


@login_required
@require_POST
def post_publish_view(request, pk):
    post = _own_post(request, pk)
    if not post.editable:
        messages.error(request, 'This post is already published.')
        return redirect('social:posts')
    claimed = SocialPost.objects.filter(pk=post.pk, status__in=('DRAFT', 'SCHEDULED', 'FAILED')).update(status='PUBLISHING')
    if not claimed:
        messages.error(request, 'This post is already being published.')
        return redirect('social:posts')
    post.refresh_from_db()
    status = services.publish_post(post)
    if status == 'PUBLISHED':
        messages.success(request, f"Published to {' and '.join(post.platforms)}.")
    elif status == 'PARTIAL':
        messages.warning(request, f'Published on one platform only. {post.error}')
    else:
        messages.error(request, f'Could not publish: {post.error}')
    return redirect('social:posts')


@login_required
@require_POST
def post_unschedule_view(request, pk):
    post = _own_post(request, pk)
    if post.status == 'SCHEDULED':
        post.status = 'DRAFT'
        post.save(update_fields=['status'])
        messages.success(request, 'Moved back to drafts.')
    return redirect('social:posts')


@login_required
@require_POST
def post_delete_view(request, pk):
    post = _own_post(request, pk)
    if post.status == 'PUBLISHING':
        messages.error(request, 'This post is being published right now.')
    else:
        post.delete()
        messages.success(request, 'Post deleted from this tool (it stays on Facebook/Instagram if already published).')
    return redirect('social:posts')


@login_required
def ideas_view(request):
    """JSON: post ideas from your own services/case studies, optionally written by the configured AI."""
    ws = _workspace(request)
    topic = (request.GET.get('topic') or '').strip()[:200]
    try:
        count = max(1, min(int(request.GET.get('count', 3)), 5))
    except ValueError:
        count = 3
    base = base_public_url(request.user)
    site = f'{base}/site/{ws.slug}/' if base else ''
    if request.GET.get('ai') == '1':
        ideas, used_ai = services.ai_ideas(request.user, ws, topic, count, site)
    else:
        ideas, used_ai = services.heuristic_ideas(ws, topic, count, site), False
    return JsonResponse({'ideas': ideas, 'ai': used_ai})


# ------------------------------------------------------------------------------------------ ads
@login_required
def ads_view(request):
    ws = _workspace(request)
    conn = services.get_connection(ws)
    return render(request, 'social/ads.html', {
        'ads': AdCampaign.objects.filter(workspace=ws)[:100], 'active': 'ads',
        'connected': bool(conn and conn.ready_for_ads),
    })


@login_required
def ad_create_view(request):
    ws = _workspace(request)
    base = base_public_url(request.user)
    initial = {'link_url': f'{base}/site/{ws.slug}/'} if base else {}
    form = AdForm(request.POST or None, request.FILES or None, initial=initial)
    if request.method == 'POST' and form.is_valid():
        ad = form.save(commit=False)
        ad.workspace = ws
        ad.save()
        messages.success(request, 'Ad saved as a draft. Nothing is sent to Meta until you press "Create on Meta".')
        return redirect('social:ads')
    return render(request, 'social/ad_form.html', {'form': form, 'title': 'New ad', 'active': 'ads'})


@login_required
def ad_edit_view(request, pk):
    ad = _own_ad(request, pk)
    if ad.on_meta:
        messages.error(request, 'This ad already exists on Meta. Pause it and create a new one to change the content.')
        return redirect('social:ads')
    form = AdForm(request.POST or None, request.FILES or None, instance=ad)
    if request.method == 'POST' and form.is_valid():
        ad = form.save(commit=False)
        ad.status, ad.error = 'DRAFT', ''
        ad.save()
        messages.success(request, 'Ad updated.')
        return redirect('social:ads')
    return render(request, 'social/ad_form.html', {'form': form, 'title': 'Edit ad', 'active': 'ads'})


@login_required
@require_POST
def ad_launch_view(request, pk):
    ad = _own_ad(request, pk)
    if ad.status in ('ACTIVE',):
        messages.error(request, 'This ad is already running.')
    elif services.launch_ad(ad):
        messages.success(request, 'Created on Meta in PAUSED state. No money is spent until you press "Go live".')
    else:
        messages.error(request, f'Could not create the ad: {ad.error}')
    return redirect('social:ads')


@login_required
@require_POST
def ad_activate_view(request, pk):
    ad = _own_ad(request, pk)
    if request.POST.get('confirm') != 'yes':
        messages.error(request, 'Please confirm the budget before going live.')
    elif not ad.on_meta:
        messages.error(request, 'Create the ad on Meta first.')
    elif services.switch_ad(ad, True):
        messages.success(request, f'Ad is live. Meta can spend up to {ad.daily_budget} per day until you pause it.')
    else:
        messages.error(request, f'Could not start the ad: {ad.error}')
    return redirect('social:ads')


@login_required
@require_POST
def ad_pause_view(request, pk):
    ad = _own_ad(request, pk)
    if services.switch_ad(ad, False):
        messages.success(request, 'Ad paused.')
    else:
        messages.error(request, f'Could not pause the ad on Meta: {ad.error}. Pause it in Meta Ads Manager to be safe.')
    return redirect('social:ads')


@login_required
@require_POST
def ad_sync_view(request, pk):
    ad = _own_ad(request, pk)
    if services.sync_ad_results(ad):
        messages.success(request, 'Results updated from Meta.')
    else:
        messages.error(request, f'Could not read results: {ad.error or "ad is not on Meta yet"}')
    return redirect('social:ads')


@login_required
@require_POST
def ad_delete_view(request, pk):
    ad = _own_ad(request, pk)
    if ad.status == 'ACTIVE':
        messages.error(request, 'Pause the running ad before deleting it.')
    else:
        note = ' It still exists in Meta Ads Manager (paused).' if ad.on_meta else ''
        ad.delete()
        messages.success(request, f'Ad deleted from this tool.{note}')
    return redirect('social:ads')
