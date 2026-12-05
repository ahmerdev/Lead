import logging
import os
import time
from datetime import datetime
from typing import List
import requests

from apps.muse.schemas import DiscoveredPost, ResearchInstruction
from .base import BaseSourceConnector

log = logging.getLogger(__name__)

SUBREDDITS = [
    'forhire',
    'freelance_forhire',
    'hireanartist',
    'designjobs',
    'jobbit',
]

CATEGORY_KEYWORDS = {
    'Software Development': ['software developer', 'python developer', 'django', 'backend developer', 'api developer', 'saas development'],
    'ERP': ['erp system', 'custom erp', 'enterprise software', 'odoo', 'inventory system'],
    'CRM': ['crm system', 'customer management', 'custom crm', 'hubspot integration'],
    'POS': ['pos system', 'point of sale', 'retail billing software'],
    'HRMS': ['hrms', 'payroll system', 'hr management'],
    'Website Development': ['web developer', 'website redesign', 'build website', 'frontend developer'],
    'WordPress': ['wordpress developer', 'woocommerce', 'elementor expert'],
    'Shopify': ['shopify developer', 'shopify store', 'e-commerce store', 'shopify expert'],
    'Graphic Design': ['graphic designer', 'branding designer', 'logo design', 'marketing collateral'],
    'UI/UX Design': ['ui/ux designer', 'figma designer', 'app ui design', 'user interface design'],
    'SEO and Digital Marketing': ['seo expert', 'seo audit', 'google ranking', 'digital marketer'],
}


class RedditDiscoveryConnector(BaseSourceConnector):
    """Discovers real public hiring and service requirement posts from Reddit."""

    platform_name = 'Reddit'

    def __init__(self):
        self.client_id = os.getenv('REDDIT_CLIENT_ID', '')
        self.client_secret = os.getenv('REDDIT_CLIENT_SECRET', '')
        self._oauth_token = None
        self._token_expiry = 0

    def _get_headers(self) -> dict:
        user_agent = os.getenv('REDDIT_USER_AGENT', 'LeadRadar-Research/2.0 (by /u/LeadRadarApp)')
        headers = {'User-Agent': user_agent}

        if self.client_id and self.client_secret:
            if not self._oauth_token or time.time() >= self._token_expiry:
                try:
                    auth = requests.auth.HTTPBasicAuth(self.client_id, self.client_secret)
                    resp = requests.post(
                        'https://www.reddit.com/api/v1/access_token',
                        auth=auth,
                        data={'grant_type': 'client_credentials'},
                        headers=headers,
                        timeout=8,
                    )
                    if resp.status_code == 200:
                        data = resp.json()
                        self._oauth_token = data.get('access_token')
                        self._token_expiry = time.time() + data.get('expires_in', 3600) - 60
                except Exception as exc:
                    log.warning(f"Reddit OAuth token fetch failed: {exc}")

            if self._oauth_token:
                headers['Authorization'] = f'bearer {self._oauth_token}'

        return headers

    def check_health(self) -> dict:
        if self.client_id and self.client_secret:
            headers = self._get_headers()
            if 'Authorization' in headers:
                return {'status': 'healthy', 'available': True, 'message': 'Reddit official OAuth API credentials active.'}
            return {'status': 'auth_failed', 'available': False, 'message': 'Reddit OAuth token request failed with given credentials.'}

        try:
            headers = self._get_headers()
            resp = requests.get('https://www.reddit.com/r/forhire/about.json', headers=headers, timeout=5)
            if resp.status_code == 200:
                return {'status': 'healthy', 'available': True, 'message': 'Reddit public search endpoint is reachable.'}
            return {
                'status': 'auth_required',
                'available': False,
                'message': 'Reddit public endpoint requires OAuth. Set REDDIT_CLIENT_ID and REDDIT_CLIENT_SECRET in .env for official API discovery.',
            }
        except Exception as exc:
            return {'status': 'error', 'available': False, 'message': f'Reddit connection failed: {exc}'}

    def search(self, instruction: ResearchInstruction, limit: int = 10) -> List[DiscoveredPost]:
        discovered = []
        headers = self._get_headers()
        is_oauth = 'Authorization' in headers
        base_api_url = 'https://oauth.reddit.com' if is_oauth else 'https://www.reddit.com'

        # Build search terms from target services
        queries = []
        for cat in instruction.target_services:
            kws = CATEGORY_KEYWORDS.get(cat, [cat.lower()])
            for kw in kws[:2]:
                queries.append((cat, kw))

        if not queries:
            queries = [('Software Development', 'software developer'), ('Website Development', 'web developer')]

        seen_ids = set()

        for category, kw in queries:
            if len(discovered) >= limit:
                break

            for sub in SUBREDDITS:
                if len(discovered) >= limit:
                    break

                search_query = f'flair:hiring "{kw}"'
                url = f"{base_api_url}/r/{sub}/search" if is_oauth else f"{base_api_url}/r/{sub}/search.json"
                params = {
                    'q': search_query,
                    'restrict_sr': 'on',
                    'sort': 'new',
                    'limit': min(25, max(5, limit * 2)),
                }

                try:
                    resp = requests.get(url, params=params, headers=headers, timeout=8)
                    if resp.status_code == 429:
                        log.warning("Reddit rate limit encountered; pausing.")
                        time.sleep(2)
                        break
                    if resp.status_code != 200:
                        continue

                    data = resp.json()
                    children = data.get('data', {}).get('children', [])

                    for child in children:
                        post = child.get('data', {})
                        post_id = post.get('id')
                        if not post_id or post_id in seen_ids:
                            continue

                        title = post.get('title', '')
                        selftext = post.get('selftext', '')
                        full_text = f"{title}\n\n{selftext}".strip()

                        # Verify hiring intent
                        title_lower = title.lower()
                        link_flair = (post.get('link_flair_text') or '').lower()
                        is_hiring = '[hiring]' in title_lower or 'hiring' in link_flair or 'looking for' in title_lower

                        if not is_hiring:
                            # Skip "[For Hire]" freelancer self-promotion posts!
                            if '[for hire]' in title_lower or 'for hire' in link_flair:
                                continue

                        seen_ids.add(post_id)
                        permalink = f"https://www.reddit.com{post.get('permalink')}"
                        created_utc = post.get('created_utc')
                        pub_date = datetime.fromtimestamp(created_utc) if created_utc else None

                        discovered.append(DiscoveredPost(
                            platform='Reddit',
                            external_id=f"reddit:{post_id}",
                            url=permalink,
                            canonical_url=self.canonicalize_url(permalink),
                            author_name=post.get('author', ''),
                            requirement_text=full_text[:4000],
                            published_date=pub_date,
                            country=instruction.target_locations if instruction.target_locations != 'Worldwide' else '',
                            location=f"r/{sub}",
                            raw_contact_email=self.extract_emails(full_text),
                            raw_contact_phone=self.extract_phone(full_text),
                            service_hint=category,
                            raw_budget=self.extract_budget_mention(full_text),
                        ))

                        if len(discovered) >= limit:
                            break

                    time.sleep(0.5)  # Polite pause between Reddit requests
                except Exception as exc:
                    log.warning(f"Error querying Reddit r/{sub} for {kw}: {exc}")
                    continue

        return discovered
