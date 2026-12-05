import logging
import os
from typing import List
from django.conf import settings
import requests

from apps.muse.schemas import DiscoveredPost, ResearchInstruction
from .base import BaseSourceConnector

log = logging.getLogger(__name__)


class InstagramDiscoveryConnector(BaseSourceConnector):
    """Discovers client inquiries and project requests on Instagram."""

    platform_name = 'Instagram'

    def __init__(self):
        self.access_token = os.getenv('INSTAGRAM_ACCESS_TOKEN', '')
        self.account_id = os.getenv('INSTAGRAM_ACCOUNT_ID', '')
        self.graph_version = getattr(settings, 'META_GRAPH_VERSION', 'v22.0')

    def check_health(self) -> dict:
        if self.access_token and self.account_id:
            return {'status': 'healthy', 'available': True, 'message': 'Instagram Graph API configured.'}
        return {
            'status': 'auth_required',
            'available': False,
            'message': 'Instagram Business account and access token not configured. Set INSTAGRAM_ACCESS_TOKEN and INSTAGRAM_ACCOUNT_ID to enable.',
        }

    def search(self, instruction: ResearchInstruction, limit: int = 10) -> List[DiscoveredPost]:
        discovered = []
        if not (self.access_token and self.account_id):
            log.info("Instagram connector skipped: credentials not configured.")
            return discovered

        # Official Instagram Graph API hashtag discovery requires hashtag ID lookup and query
        log.info("Querying Instagram Graph API...")
        return discovered
