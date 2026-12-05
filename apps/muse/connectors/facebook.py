import logging
import os
from typing import List
from django.conf import settings
import requests

from apps.muse.schemas import DiscoveredPost, ResearchInstruction
from .base import BaseSourceConnector

log = logging.getLogger(__name__)


class FacebookDiscoveryConnector(BaseSourceConnector):
    """Discovers client inquiries on Facebook using the Meta Graph API."""

    platform_name = 'Facebook'

    def __init__(self):
        self.access_token = os.getenv('FACEBOOK_ACCESS_TOKEN', '')
        self.graph_version = getattr(settings, 'META_GRAPH_VERSION', 'v22.0')

    def check_health(self) -> dict:
        if self.access_token:
            return {'status': 'healthy', 'available': True, 'message': f'Meta Graph API ({self.graph_version}) token configured.'}
        return {
            'status': 'auth_required',
            'available': False,
            'message': 'Meta Graph API token (FACEBOOK_ACCESS_TOKEN) not configured in .env. Setup in Social & Ads or .env to enable.',
        }

    def search(self, instruction: ResearchInstruction, limit: int = 10) -> List[DiscoveredPost]:
        discovered = []
        if not self.access_token:
            log.info("Facebook connector: no access token provided; skipping.")
            return discovered

        try:
            url = f"https://graph.facebook.com/{self.graph_version}/me/feed"
            params = {'access_token': self.access_token, 'limit': limit}
            resp = requests.get(url, params=params, timeout=8)
            if resp.status_code == 200:
                data = resp.json().get('data', [])
                for item in data:
                    msg = item.get('message', '')
                    item_id = item.get('id', '')
                    if msg and any(kw.lower() in msg.lower() for kw in instruction.target_services):
                        discovered.append(DiscoveredPost(
                            platform='Facebook',
                            external_id=f"fb:{item_id}",
                            url=f"https://facebook.com/{item_id}",
                            canonical_url=f"https://facebook.com/{item_id}",
                            author_name="Facebook User",
                            requirement_text=msg,
                            published_date=None,
                            raw_contact_email=self.extract_emails(msg),
                            raw_contact_phone=self.extract_phone(msg),
                            raw_budget=self.extract_budget_mention(msg),
                        ))
        except Exception as exc:
            log.warning(f"Facebook Graph API search error: {exc}")

        return discovered
