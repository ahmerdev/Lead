import logging
import os
import re
from typing import List
from urllib.parse import quote_plus
import requests

from apps.muse.schemas import DiscoveredPost, ResearchInstruction
from .base import BaseSourceConnector

log = logging.getLogger(__name__)


class GoogleDiscoveryConnector(BaseSourceConnector):
    """Discovers public client requirements and requests indexed by Google."""

    platform_name = 'Google'

    def __init__(self):
        self.api_key = os.getenv('GOOGLE_SEARCH_API_KEY', '')
        self.cx = os.getenv('GOOGLE_SEARCH_CX', '')

    def check_health(self) -> dict:
        if self.api_key and self.cx:
            return {'status': 'healthy', 'available': True, 'message': 'Google Custom Search API configured.'}
        return {
            'status': 'fallback',
            'available': True,
            'message': 'Official Google API key not set; operating in public search operator discovery mode.',
        }

    def search(self, instruction: ResearchInstruction, limit: int = 10) -> List[DiscoveredPost]:
        discovered = []

        # If official Custom Search API is configured:
        if self.api_key and self.cx:
            return self._search_via_api(instruction, limit)

        # Fallback to public search operators
        return self._search_via_public_operators(instruction, limit)

    def _search_via_api(self, instruction: ResearchInstruction, limit: int) -> List[DiscoveredPost]:
        discovered = []
        services = instruction.target_services or ['Custom Software Development', 'Website Development']

        for service in services:
            if len(discovered) >= limit:
                break

            query = f'"looking for" "{service}" intext:hiring OR intext:budget'
            if instruction.target_locations and instruction.target_locations != 'Worldwide':
                query += f' location:"{instruction.target_locations}"'

            url = "https://www.googleapis.com/customsearch/v1"
            params = {
                'key': self.api_key,
                'cx': self.cx,
                'q': query,
                'num': min(10, limit),
            }

            try:
                resp = requests.get(url, params=params, timeout=10)
                if resp.status_code == 200:
                    items = resp.json().get('items', [])
                    for item in items:
                        link = item.get('link', '')
                        title = item.get('title', '')
                        snippet = item.get('snippet', '')
                        full_text = f"{title}\n{snippet}"

                        discovered.append(DiscoveredPost(
                            platform='Google',
                            external_id=f"google:{abs(hash(link))}",
                            url=link,
                            canonical_url=self.canonicalize_url(link),
                            author_name=item.get('displayLink', ''),
                            requirement_text=full_text,
                            published_date=None,
                            country=instruction.target_locations if instruction.target_locations != 'Worldwide' else '',
                            service_hint=service,
                            raw_contact_email=self.extract_emails(full_text),
                            raw_contact_phone=self.extract_phone(full_text),
                            raw_budget=self.extract_budget_mention(full_text),
                        ))
            except Exception as exc:
                log.warning(f"Google API search error: {exc}")

        return discovered

    def _search_via_public_operators(self, instruction: ResearchInstruction, limit: int) -> List[DiscoveredPost]:
        """Discovers public requirement requests via public web discovery operators."""
        discovered = []
        services = instruction.target_services or ['software development', 'website development']
        headers = {'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36'}

        for service in services[:3]:
            if len(discovered) >= limit:
                break

            search_phrase = f'intitle:"looking for" "{service}" "budget"'
            url = f"https://html.duckduckgo.com/html/?q={quote_plus(search_phrase)}"

            try:
                resp = requests.get(url, headers=headers, timeout=8)
                if resp.status_code == 200:
                    from bs4 import BeautifulSoup
                    soup = BeautifulSoup(resp.text, 'html.parser')
                    results = soup.select('.result__body')

                    for res in results[:limit]:
                        title_el = res.select_one('.result__title')
                        snippet_el = res.select_one('.result__snippet')
                        url_el = res.select_one('.result__url')

                        title = title_el.get_text(strip=True) if title_el else ''
                        snippet = snippet_el.get_text(strip=True) if snippet_el else ''
                        link = url_el.get('href') if url_el else (title_el.find('a')['href'] if title_el and title_el.find('a') else '')

                        if not link or not snippet:
                            continue

                        # Clean DDG redirect URL if present
                        if 'uddg=' in link:
                            from urllib.parse import parse_qs, unquote
                            match = re.search(r'uddg=([^&]+)', link)
                            if match:
                                link = unquote(match.group(1))

                        full_text = f"{title}\n{snippet}"

                        discovered.append(DiscoveredPost(
                            platform='Google',
                            external_id=f"web:{abs(hash(link))}",
                            url=link,
                            canonical_url=self.canonicalize_url(link),
                            author_name=title[:50],
                            requirement_text=full_text,
                            published_date=None,
                            country=instruction.target_locations if instruction.target_locations != 'Worldwide' else '',
                            service_hint=service,
                            raw_contact_email=self.extract_emails(full_text),
                            raw_contact_phone=self.extract_phone(full_text),
                            raw_budget=self.extract_budget_mention(full_text),
                        ))

                        if len(discovered) >= limit:
                            break
            except Exception as exc:
                log.warning(f"Public discovery search failed: {exc}")

        return discovered
