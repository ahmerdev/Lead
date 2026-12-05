import logging
import os
from datetime import datetime
from typing import List
import requests

from apps.muse.schemas import DiscoveredPost, ResearchInstruction
from .base import BaseSourceConnector

log = logging.getLogger(__name__)


class XDiscoveryConnector(BaseSourceConnector):
    """Discovers client project requests on X (Twitter) using the official API v2."""

    platform_name = 'X'

    def __init__(self):
        self.bearer_token = os.getenv('X_BEARER_TOKEN') or os.getenv('TWITTER_BEARER_TOKEN', '')

    def check_health(self) -> dict:
        if self.bearer_token:
            return {'status': 'healthy', 'available': True, 'message': 'X (Twitter) API v2 Bearer Token configured.'}
        return {
            'status': 'auth_required',
            'available': False,
            'message': 'Official X API Bearer Token (X_BEARER_TOKEN) not configured in .env. Add it to enable live X post discovery.',
        }

    def search(self, instruction: ResearchInstruction, limit: int = 10) -> List[DiscoveredPost]:
        discovered = []
        if not self.bearer_token:
            log.info("X connector skipped: Bearer token not provided.")
            return discovered

        services = instruction.target_services or ['developer', 'website']
        headers = {'Authorization': f'Bearer {self.bearer_token}'}

        for service in services[:2]:
            if len(discovered) >= limit:
                break

            query = f'("looking for" OR "hiring") "{service}" -is:retweet lang:en'
            url = 'https://api.twitter.com/2/tweets/search/recent'
            params = {
                'query': query,
                'max_results': min(20, max(10, limit)),
                'tweet.fields': 'created_at,author_id,text',
            }

            try:
                resp = requests.get(url, headers=headers, params=params, timeout=8)
                if resp.status_code == 200:
                    tweets = resp.json().get('data', [])
                    for tweet in tweets:
                        tweet_id = tweet.get('id', '')
                        text = tweet.get('text', '')
                        created_at_str = tweet.get('created_at', '')
                        pub_date = None
                        if created_at_str:
                            try:
                                pub_date = datetime.fromisoformat(created_at_str.replace('Z', '+00:00'))
                            except Exception:
                                pass

                        tweet_url = f"https://x.com/i/status/{tweet_id}"
                        discovered.append(DiscoveredPost(
                            platform='X',
                            external_id=f"x:{tweet_id}",
                            url=tweet_url,
                            canonical_url=tweet_url,
                            author_name=f"User {tweet.get('author_id', '')}",
                            requirement_text=text,
                            published_date=pub_date,
                            raw_contact_email=self.extract_emails(text),
                            raw_contact_phone=self.extract_phone(text),
                            service_hint=service,
                            raw_budget=self.extract_budget_mention(text),
                        ))
                elif resp.status_code == 429:
                    log.warning("X API rate limit reached.")
                    break
            except Exception as exc:
                log.warning(f"X API search error: {exc}")

        return discovered
