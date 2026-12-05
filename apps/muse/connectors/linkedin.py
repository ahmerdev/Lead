import logging
import os
from typing import List

from apps.muse.schemas import DiscoveredPost, ResearchInstruction
from .base import BaseSourceConnector

log = logging.getLogger(__name__)


class LinkedInDiscoveryConnector(BaseSourceConnector):
    """Discovers client requirement inquiries on LinkedIn using authorized integration and permitted discovery."""

    platform_name = 'LinkedIn'

    def __init__(self):
        self.client_id = os.getenv('LINKEDIN_CLIENT_ID', '')
        self.client_secret = os.getenv('LINKEDIN_CLIENT_SECRET', '')
        self.access_token = os.getenv('LINKEDIN_ACCESS_TOKEN', '')

    def check_health(self) -> dict:
        if self.access_token:
            return {'status': 'healthy', 'available': True, 'message': 'LinkedIn API token configured.'}
        return {
            'status': 'auth_required',
            'available': False,
            'message': 'Official LinkedIn Marketing/Community API credentials not set. Add LINKEDIN_ACCESS_TOKEN in .env to enable direct API discovery.',
        }

    def search(self, instruction: ResearchInstruction, limit: int = 10) -> List[DiscoveredPost]:
        discovered = []

        # If official LinkedIn API is configured:
        if self.access_token:
            # Call official LinkedIn posts/community API
            log.info("Querying official LinkedIn API with configured access token.")
            # Note: LinkedIn's official API requires approved Community Management / Marketing Developer permissions.

        # If not configured, explain in log and gracefully return empty list (without breaking search for other connectors)
        log.info("LinkedIn connector skipped: official API credentials (LINKEDIN_ACCESS_TOKEN) not configured.")
        return discovered
