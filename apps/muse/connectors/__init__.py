from .base import BaseSourceConnector
from .google import GoogleDiscoveryConnector
from .linkedin import LinkedInDiscoveryConnector
from .facebook import FacebookDiscoveryConnector
from .instagram import InstagramDiscoveryConnector
from .reddit import RedditDiscoveryConnector
from .twitter import XDiscoveryConnector

CONNECTORS = {
    'Reddit': RedditDiscoveryConnector,
    'Google': GoogleDiscoveryConnector,
    'LinkedIn': LinkedInDiscoveryConnector,
    'Facebook': FacebookDiscoveryConnector,
    'Instagram': InstagramDiscoveryConnector,
    'X': XDiscoveryConnector,
}


def get_connector(platform: str) -> BaseSourceConnector:
    connector_class = CONNECTORS.get(platform)
    if not connector_class:
        raise ValueError(f"Unknown discovery connector platform: {platform}")
    return connector_class()
