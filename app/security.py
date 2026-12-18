import asyncio, ipaddress, socket
from urllib.parse import urlparse
from app.config import settings

async def validate_public_url(url):
    parsed = urlparse(url)
    if parsed.scheme not in {"http","https"} or not parsed.hostname:
        raise ValueError("Only public HTTP/HTTPS URLs are allowed")
    host = parsed.hostname.lower().rstrip(".")
    if any(host == d or host.endswith("." + d) for d in settings.security["blocked_domains"]):
        raise ValueError("Blocked domain")
    loop = asyncio.get_running_loop()
    infos = await loop.getaddrinfo(host, parsed.port or (443 if parsed.scheme=="https" else 80),
                                   type=socket.SOCK_STREAM)
    for info in infos:
        ip = ipaddress.ip_address(info[4][0])
        if (ip.is_private or ip.is_loopback or ip.is_link_local or ip.is_reserved
            or ip.is_multicast or ip.is_unspecified):
            if not settings.security["allow_private_targets"]:
                raise ValueError(f"Non-public target blocked: {ip}")
