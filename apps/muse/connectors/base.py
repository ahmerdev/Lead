import logging
import re
from abc import ABC, abstractmethod
from typing import List, Optional
from urllib.parse import urlparse, urlunparse

from apps.muse.schemas import DiscoveredPost, ResearchInstruction

log = logging.getLogger(__name__)


class BaseSourceConnector(ABC):
    """Abstract base connector for external platform discovery."""

    platform_name: str = 'Base'

    @abstractmethod
    def search(self, instruction: ResearchInstruction, limit: int = 10) -> List[DiscoveredPost]:
        """Perform research query on public platform data and return DiscoveredPost objects."""
        pass

    @abstractmethod
    def check_health(self) -> dict:
        """Check API credentials, rate limits, and platform accessibility."""
        pass

    def canonicalize_url(self, raw_url: str) -> str:
        """Strip tracking query parameters (utm_*, fbclid, ref, etc.) for clean deduplication."""
        if not raw_url:
            return ""
        try:
            parsed = urlparse(raw_url)
            query_params = []
            if parsed.query:
                for param in parsed.query.split('&'):
                    if '=' in param:
                        key, val = param.split('=', 1)
                        if not key.lower().startswith(('utm_', 'fbclid', 'ref', 'source', 'gclid')):
                            query_params.append(f"{key}={val}")
            clean_query = '&'.join(query_params)
            return urlunparse((parsed.scheme, parsed.netloc, parsed.path, parsed.params, clean_query, ''))
        except Exception:
            return raw_url

    def extract_budget_mention(self, text: str) -> str:
        """Extract explicit budget figures or ranges (e.g. $500, $2k-$5k, £1000). Never invents figures."""
        if not text:
            return ""
        patterns = [
            r'(\$\s*\d+(?:[,\.]\d+)?(?:\s*k|\s*K)?(?:\s*-\s*\$?\s*\d+(?:[,\.]\d+)?(?:\s*k|\s*K)?)?)',
            r'(budget\s*:\s*[\$€£A-Z]{0,3}\s*\d+(?:[,\.]\d+)?(?:\s*k|\s*K)?)',
            r'([€£]\s*\d+(?:[,\.]\d+)?(?:\s*k|\s*K)?)',
            r'(\d+(?:,\d+)?\s*(?:USD|EUR|GBP|AUD|CAD|PKR|AED))',
        ]
        for pattern in patterns:
            match = re.search(pattern, text, re.IGNORECASE)
            if match:
                return match.group(1).strip()
        return ""

    def extract_emails(self, text: str) -> str:
        """Extract valid email address if explicitly present in public post."""
        if not text:
            return ""
        matches = re.findall(r'[a-zA-Z0-9._%+-]+@[a-zA-Z0-9.-]+\.[a-zA-Z]{2,}', text)
        for email in matches:
            email_lower = email.lower()
            if not any(bad in email_lower for bad in ['example.com', 'sample', 'test@', 'noreply']):
                return email
        return ""

    def extract_phone(self, text: str) -> str:
        """Extract telephone number if explicitly present."""
        if not text:
            return ""
        match = re.search(r'(?:\+?\d{1,3}[-.\s]?)?\(?\d{3}\)?[-.\s]?\d{3}[-.\s]?\d{4}', text)
        return match.group(0).strip() if match else ""
