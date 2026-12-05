"""Thin client for the Meta Graph / Marketing API.

Rules: the token travels in the Authorization header (never in a URL), every call has a timeout, and every failure
becomes a MetaError whose message is safe to show to the user. Nothing here is simulated: if Meta says no, we say so.
"""
import json
import logging

import requests
from django.conf import settings

log = logging.getLogger(__name__)

GRAPH = 'https://graph.facebook.com'


class MetaError(Exception):
    """Message is safe to show to the user."""


def graph_version():
    return getattr(settings, 'META_GRAPH_VERSION', 'v22.0')


def explain(err):
    code = err.get('code')
    sub = err.get('error_subcode')
    msg = err.get('error_user_msg') or err.get('message') or 'Unknown error'
    if code == 190:
        return 'Meta rejected the access token (expired, revoked or wrong). Create a new token and save it again in Connection.'
    if code in (4, 17, 32, 613):
        return f'Meta is limiting requests right now (rate limit). Try again in a few minutes. ({msg})'
    if code in (10, 200, 283, 803) or (code == 100 and 'permission' in msg.lower()):
        return f'Your token does not have permission for this action. {msg}'
    if sub == 2446289:
        return f'Instagram is still processing the image. Try again in a minute. ({msg})'
    return f'Meta says: {msg}'


def call(method, path, token, params=None, files=None, timeout=30):
    """One Graph API request. Returns the decoded JSON dict."""
    if not token:
        raise MetaError('No Meta access token saved yet. Open the Connection tab first.')
    url = f"{GRAPH}/{graph_version()}/{path.lstrip('/')}"
    headers = {'Authorization': f'Bearer {token}'}
    params = {k: v for k, v in (params or {}).items() if v is not None}
    try:
        if method == 'GET':
            resp = requests.get(url, params=params, headers=headers, timeout=timeout)
        else:
            resp = requests.post(url, data=params, files=files, headers=headers, timeout=timeout)
    except requests.RequestException as exc:
        raise MetaError(f'Could not reach Meta ({exc.__class__.__name__}). Check the internet connection and try again.') from exc
    try:
        data = resp.json()
    except ValueError:
        raise MetaError(f'Meta returned an unexpected answer (HTTP {resp.status_code}).')
    if isinstance(data, dict) and data.get('error'):
        raise MetaError(explain(data['error']))
    if resp.status_code >= 400:
        raise MetaError(f'Meta returned HTTP {resp.status_code}.')
    return data


# ----------------------------------------------------------------------------- connection test
def check_connection(conn):
    """Verify page / Instagram / ad account with real calls. Returns list of (label, ok, message)."""
    token = conn.access_token
    checks = []
    if conn.page_id:
        try:
            page = call('GET', conn.page_id, token, {'fields': 'name,fan_count'})
            conn.page_name = page.get('name', '')[:200]
            checks.append(('Facebook Page', True, f"{page.get('name', conn.page_id)}" + (f" ({page['fan_count']} followers)" if page.get('fan_count') is not None else '')))
        except MetaError as exc:
            checks.append(('Facebook Page', False, str(exc)))
    else:
        checks.append(('Facebook Page', False, 'Page ID is empty.'))
    if conn.ig_user_id:
        try:
            ig = call('GET', conn.ig_user_id, token, {'fields': 'username'})
            checks.append(('Instagram', True, f"@{ig.get('username', conn.ig_user_id)}"))
        except MetaError as exc:
            checks.append(('Instagram', False, str(exc)))
    if conn.ad_account_id:
        try:
            acct = call('GET', conn.ad_account_id, token, {'fields': 'name,currency,account_status'})
            ok = acct.get('account_status') == 1
            checks.append(('Ad account', ok, f"{acct.get('name', '')} - {acct.get('currency', '')}" + ('' if ok else ' (account is not active - check payment method in Meta Ads Manager)')))
        except MetaError as exc:
            checks.append(('Ad account', False, str(exc)))
    return checks


# ----------------------------------------------------------------------------- posting
def post_facebook(conn, text, image_url='', image_file=None, link=''):
    token = conn.access_token
    if image_url:
        data = call('POST', f'{conn.page_id}/photos', token, {'url': image_url, 'caption': text, 'published': 'true'})
        return data.get('post_id') or data.get('id', '')
    if image_file is not None:
        data = call('POST', f'{conn.page_id}/photos', token, {'caption': text, 'published': 'true'}, files={'source': image_file}, timeout=90)
        return data.get('post_id') or data.get('id', '')
    params = {'message': text}
    if link:
        params['link'] = link
    return call('POST', f'{conn.page_id}/feed', token, params).get('id', '')


def post_instagram(conn, text, image_url, wait=lambda s: None):
    """Instagram posts are two steps: create a media container, then publish it."""
    token = conn.access_token
    container = call('POST', f'{conn.ig_user_id}/media', token, {'image_url': image_url, 'caption': text}).get('id')
    if not container:
        raise MetaError('Instagram did not accept the image.')
    for attempt in range(6):
        status = call('GET', container, token, {'fields': 'status_code'}).get('status_code', 'FINISHED')
        if status == 'FINISHED':
            break
        if status == 'ERROR':
            raise MetaError('Instagram could not process this image (use a JPG/PNG that is publicly reachable).')
        wait(3)
    return call('POST', f'{conn.ig_user_id}/media_publish', token, {'creation_id': container}).get('id', '')


# ----------------------------------------------------------------------------- ads
def _j(value):
    return json.dumps(value, separators=(',', ':'))


def ensure_ad_objects(conn, c, image_url=''):
    """Create (or resume creating) campaign, ad set, creative and ad - all PAUSED. Saves ids as it goes."""
    token, act = conn.access_token, conn.ad_account_id
    if not c.meta_campaign_id:
        c.meta_campaign_id = call('POST', f'{act}/campaigns', token, {
            'name': c.name, 'objective': c.objective, 'status': 'PAUSED',
            'special_ad_categories': '[]', 'is_adset_budget_sharing_enabled': 'false'}).get('id', '')
        c.save(update_fields=['meta_campaign_id'])
    if not c.meta_adset_id:
        targeting = {'geo_locations': {'countries': c.country_list or ['PK']}, 'age_min': c.age_min, 'age_max': c.age_max,
                     'targeting_automation': {'advantage_audience': 0}}
        if c.gender in ('1', '2'):
            targeting['genders'] = [int(c.gender)]
        params = {
            'name': f'{c.name} - audience', 'campaign_id': c.meta_campaign_id,
            'daily_budget': int(round(c.daily_budget * 100)), 'billing_event': 'IMPRESSIONS',
            'optimization_goal': 'REACH' if c.objective == 'OUTCOME_AWARENESS' else 'LINK_CLICKS',
            'bid_strategy': 'LOWEST_COST_WITHOUT_CAP', 'targeting': _j(targeting), 'status': 'PAUSED'}
        if c.objective != 'OUTCOME_AWARENESS':
            params['destination_type'] = 'WEBSITE'
        if c.end_date:
            params['end_time'] = c.end_date.strftime('%Y-%m-%dT23:59:00+0000')
        c.meta_adset_id = call('POST', f'{act}/adsets', token, params).get('id', '')
        c.save(update_fields=['meta_adset_id'])
    if not c.meta_creative_id:
        link_data = {'link': c.link_url, 'message': c.primary_text, 'name': c.headline,
                     'call_to_action': {'type': c.call_to_action, 'value': {'link': c.link_url}}}
        if image_url:
            link_data['picture'] = image_url
        c.meta_creative_id = call('POST', f'{act}/adcreatives', token, {
            'name': f'{c.name} - creative', 'object_story_spec': _j({'page_id': conn.page_id, 'link_data': link_data})}).get('id', '')
        c.save(update_fields=['meta_creative_id'])
    if not c.meta_ad_id:
        c.meta_ad_id = call('POST', f'{act}/ads', token, {
            'name': f'{c.name} - ad', 'adset_id': c.meta_adset_id, 'creative': _j({'creative_id': c.meta_creative_id}),
            'status': 'PAUSED'}).get('id', '')
        c.save(update_fields=['meta_ad_id'])


def set_ad_status(conn, c, status):
    """status is 'ACTIVE' or 'PAUSED'. Campaign, ad set and ad are switched together."""
    token = conn.access_token
    for obj_id in (c.meta_campaign_id, c.meta_adset_id, c.meta_ad_id):
        if obj_id:
            call('POST', obj_id, token, {'status': status})


def fetch_insights(conn, c):
    data = call('GET', f'{c.meta_ad_id}/insights', conn.access_token, {'fields': 'impressions,clicks,spend', 'date_preset': 'maximum'}).get('data') or []
    return data[0] if data else {}
