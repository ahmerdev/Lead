"""Publishing posts, launching ads and generating post ideas. Views and the cron command call these."""
import logging
import time
from decimal import Decimal

from django.utils import timezone

from apps.accounts.services import base_public_url

from . import meta
from .models import AdCampaign, MetaConnection, SocialPost

log = logging.getLogger(__name__)


def get_connection(workspace):
    return MetaConnection.objects.filter(workspace=workspace).first()


def public_media_url(workspace, field):
    """Absolute, internet-reachable URL of an uploaded image, or '' when we cannot build one (localhost / no base URL)."""
    if not field:
        return ''
    try:
        path = field.url
    except ValueError:
        return ''
    base = base_public_url(workspace.owner)
    if not base or any(h in base for h in ('localhost', '127.0.0.1', '0.0.0.0')):
        return ''
    return f'{base}{path}'


def validate_post(post, conn):
    """Return a list of problems that would stop this post from being published."""
    problems = []
    if not (post.text or '').strip():
        problems.append('The post text is empty.')
    if not (post.to_facebook or post.to_instagram):
        problems.append('Choose Facebook, Instagram or both.')
    if post.to_instagram and not post.image:
        problems.append('Instagram posts need an image.')
    if conn is None or not conn.ready_for_posts:
        problems.append('Connect your Facebook Page first (Connection tab).')
    elif post.to_instagram and not conn.ig_user_id:
        problems.append('Add your Instagram business account ID in the Connection tab to post to Instagram.')
    if post.to_instagram and post.image and not public_media_url(post.workspace, post.image):
        problems.append("Instagram must download the image from the internet. Set your 'Public site URL' in Settings > Agency & Branding to your live address (not localhost).")
    return problems


def publish_post(post, sleep=time.sleep):
    """Publish now to the chosen platforms. Updates and saves the post. Returns the final status."""
    conn = get_connection(post.workspace)
    problems = validate_post(post, conn)
    if problems:
        post.status, post.error = 'FAILED', ' '.join(problems)
        post.save(update_fields=['status', 'error'])
        return post.status
    errors, ok = [], []
    image_url = public_media_url(post.workspace, post.image)
    if post.to_facebook:
        try:
            if image_url:
                post.fb_post_id = meta.post_facebook(conn, post.text, image_url=image_url)
            elif post.image:
                with post.image.open('rb') as fh:
                    post.fb_post_id = meta.post_facebook(conn, post.text, image_file=fh)
            else:
                post.fb_post_id = meta.post_facebook(conn, post.text, link=post.link)
            ok.append('Facebook')
        except (meta.MetaError, OSError) as exc:
            errors.append(f'Facebook: {exc}')
    if post.to_instagram:
        try:
            post.ig_media_id = meta.post_instagram(conn, post.text, image_url, wait=sleep)
            ok.append('Instagram')
        except meta.MetaError as exc:
            errors.append(f'Instagram: {exc}')
    wanted = len(post.platforms)
    post.error = ' | '.join(errors)
    if len(ok) == wanted:
        post.status, post.published_at = 'PUBLISHED', timezone.now()
    elif ok:
        post.status, post.published_at = 'PARTIAL', timezone.now()
    else:
        post.status = 'FAILED'
    post.save()
    return post.status


def publish_due_posts(now=None, sleep=time.sleep):
    """Cron entry point: publish every scheduled post whose time has come. Each post is claimed first so it never posts twice."""
    now = now or timezone.now()
    done = {'published': 0, 'failed': 0}
    for pk in list(SocialPost.objects.filter(status='SCHEDULED', scheduled_at__lte=now).values_list('pk', flat=True)):
        claimed = SocialPost.objects.filter(pk=pk, status='SCHEDULED').update(status='PUBLISHING')
        if not claimed:
            continue
        post = SocialPost.objects.select_related('workspace__owner').get(pk=pk)
        try:
            status = publish_post(post, sleep=sleep)
        except Exception as exc:                 # never leave a post stuck in PUBLISHING
            log.exception('scheduled post %s crashed', pk)
            post.status, post.error = 'FAILED', f'Unexpected error: {exc.__class__.__name__}'
            post.save(update_fields=['status', 'error'])
            status = 'FAILED'
        done['published' if status in ('PUBLISHED', 'PARTIAL') else 'failed'] += 1
    return done


# ------------------------------------------------------------------------------------------ ads
def ad_problems(campaign, conn):
    problems = []
    if conn is None or not conn.ready_for_ads:
        problems.append('Connect your Facebook Page and Ad account first (Connection tab).')
    if campaign.daily_budget < Decimal('1'):
        problems.append('Daily budget must be at least 1.')
    if campaign.age_min < 18 or campaign.age_max < campaign.age_min or campaign.age_max > 65:
        problems.append('Age range must be between 18 and 65.')
    if not campaign.country_list or any(len(c) != 2 or not c.isalpha() for c in campaign.country_list):
        problems.append('Countries must be two-letter codes like PK, AE, GB.')
    return problems


def launch_ad(campaign):
    """Create everything on Meta in PAUSED state (nothing is spent). Safe to retry: it resumes where it stopped."""
    conn = get_connection(campaign.workspace)
    problems = ad_problems(campaign, conn)
    if problems:
        campaign.status, campaign.error = 'FAILED', ' '.join(problems)
        campaign.save(update_fields=['status', 'error'])
        return False
    try:
        meta.ensure_ad_objects(conn, campaign, image_url=public_media_url(campaign.workspace, campaign.image))
    except meta.MetaError as exc:
        campaign.status, campaign.error = 'FAILED', str(exc)
        campaign.save(update_fields=['status', 'error'])
        return False
    campaign.status, campaign.error = 'PAUSED', ''
    campaign.save(update_fields=['status', 'error'])
    return True


def switch_ad(campaign, active):
    conn = get_connection(campaign.workspace)
    if conn is None or not campaign.on_meta:
        campaign.error = 'This ad is not on Meta yet.'
        campaign.save(update_fields=['error'])
        return False
    try:
        meta.set_ad_status(conn, campaign, 'ACTIVE' if active else 'PAUSED')
    except meta.MetaError as exc:
        campaign.error = str(exc)
        campaign.save(update_fields=['error'])
        return False
    campaign.status = 'ACTIVE' if active else 'STOPPED'
    campaign.error = ''
    campaign.save(update_fields=['status', 'error'])
    return True


def sync_ad_results(campaign):
    conn = get_connection(campaign.workspace)
    if conn is None or not campaign.meta_ad_id:
        return False
    try:
        data = meta.fetch_insights(conn, campaign)
    except meta.MetaError as exc:
        campaign.error = str(exc)
        campaign.save(update_fields=['error'])
        return False
    campaign.impressions = int(data.get('impressions') or 0)
    campaign.clicks = int(data.get('clicks') or 0)
    campaign.spend = Decimal(str(data.get('spend') or '0'))
    campaign.results_synced_at = timezone.now()
    campaign.error = ''
    campaign.save(update_fields=['impressions', 'clicks', 'spend', 'results_synced_at', 'error'])
    return True


# ------------------------------------------------------------------------------------------ ideas
def _hashtags(words):
    tags = []
    for w in words:
        t = ''.join(ch for ch in w.title() if ch.isalnum())
        if len(t) > 2 and f'#{t}' not in tags:
            tags.append(f'#{t}')
    return ' '.join(tags[:5])


def heuristic_ideas(workspace, topic='', count=4, site_url=''):
    """Post ideas built from the agency's own published services and case studies - no AI key needed."""
    from apps.website.models import CaseStudy, Service
    ideas = []
    cta = f'Get a free quote: {site_url}' if site_url else 'Message us for a free quote.'
    for s in Service.objects.filter(workspace=workspace, is_published=True)[:count]:
        feats = '\n'.join(f'- {f}' for f in s.feature_list[:3])
        body = f'{s.title}\n\n{s.short_description}' + (f'\n\n{feats}' if feats else '') + f'\n\n{cta}'
        ideas.append(body + '\n\n' + _hashtags([s.title.split()[0], 'Business', 'Growth', 'Pakistan']))
    for c in CaseStudy.objects.filter(workspace=workspace, is_published=True)[:max(0, count - len(ideas))]:
        metric = f' Result: {c.metric_list[0][0]} {c.metric_list[0][1]}.' if c.metric_list else ''
        ideas.append(f'Case study: {c.title}\n\n{c.summary}{metric}\n\n{cta}\n\n' + _hashtags([c.industry or 'Business', 'CaseStudy', 'Growth']))
    if topic and not ideas:
        ideas.append(f'{topic}\n\n{cta}')
    return ideas[:count]


def ai_ideas(user, workspace, topic, count, site_url=''):
    """Ask the configured AI (Claude / Gemini) for post ideas; fall back to the built-in ones. Returns (ideas, used_ai)."""
    base = heuristic_ideas(workspace, topic, count, site_url)
    try:
        from apps.ai_engine import llm
        if not llm.available_providers(user):
            return base, False
        from apps.website.models import Service
        services = '; '.join(f'{x.title}: {x.short_description}' for x in Service.objects.filter(workspace=workspace, is_published=True)[:8])
        prompt = (f'Write {count} different social media posts (Facebook/Instagram) for a software and web agency.\n'
                  f'Services: {services or "websites, software, SEO"}.\nTopic or angle: {topic or "attract new business clients"}.\n'
                  f'Rules: plain text, no emojis, under 600 characters each, a clear call to action'
                  f'{(" pointing to " + site_url) if site_url else ""}, at most 4 hashtags, never invent clients, prices or results.\n'
                  'Return JSON: {"posts": ["...", "..."]}')
        data, _provider = llm.generate_json(prompt, system='You write honest, concise marketing copy.', user=user, max_tokens=1500)
        posts = [p.strip() for p in (data or {}).get('posts', []) if isinstance(p, str) and p.strip()]
        if posts:
            return posts[:count], True
    except Exception as exc:  # AI is optional: any failure just means we use the built-in ideas
        log.warning('AI post ideas failed: %s', exc)
    return base, False
