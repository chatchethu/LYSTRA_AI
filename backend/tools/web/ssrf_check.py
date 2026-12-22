import ipaddress
import socket
import asyncio
from urllib.parse import urlparse

class SSRFBlockedError(ValueError): pass
class InvalidURLError(ValueError): pass

_NAT64_NETWORK = ipaddress.IPv6Network("64:ff9b::/96")

def is_internal_ip(ip_str: str) -> bool:
    try:
        ip = ipaddress.ip_address(ip_str)
        # Unwrap IPv4-mapped IPv6 addresses (e.g., ::ffff:127.0.0.1)
        if getattr(ip, "ipv4_mapped", None) is not None:
            ip = ip.ipv4_mapped
        # Unwrap NAT64 (64:ff9b::/96) to validate the embedded destination IPv4 address
        elif isinstance(ip, ipaddress.IPv6Address) and ip in _NAT64_NETWORK:
            ip = ipaddress.IPv4Address(int(ip) & 0xFFFFFFFF)
        if ip.is_private or ip.is_loopback or ip.is_link_local or ip.is_multicast or ip.is_reserved or ip.is_unspecified:
            return True
        if str(ip) == "169.254.169.254":
            return True
        return False
    except ValueError:
        # Fail closed on unparseable IP strings
        return True

_BLOCKED_PORTS = {22, 23, 25, 110, 143, 445, 3306, 5432, 6379, 9200, 11211, 27017}

async def validate_url(url: str, dns_timeout: float = 5.0) -> str:
    """
    Validates a URL against SSRF attacks.
    Returns the resolved, safe IP address to be used for the actual connection 
    to prevent DNS rebinding attacks.
    """
    parsed = urlparse(url)
    scheme = (parsed.scheme or "").lower()
    if scheme not in ('http', 'https'):
        raise InvalidURLError(f"Invalid scheme: {parsed.scheme}")
    if parsed.username is not None or parsed.password is not None:
        raise InvalidURLError("Credentialed URLs are not allowed")
    if parsed.port is not None and parsed.port in _BLOCKED_PORTS:
        raise SSRFBlockedError(f"Blocked destination port: {parsed.port}")
        
    hostname = parsed.hostname
    if not hostname:
        raise InvalidURLError("No hostname in URL")
        
    # Fix #3: Bounded async DNS resolution
    loop = asyncio.get_running_loop()
    try:
        addr_info = await asyncio.wait_for(loop.getaddrinfo(hostname, None), timeout=dns_timeout)
    except asyncio.TimeoutError:
        raise InvalidURLError(f"DNS resolution timed out for {hostname}")
    except socket.gaierror:
        raise InvalidURLError(f"DNS resolution failed for {hostname}")
        
    safe_ip = None
    for res in addr_info:
        ip = res[4][0]
        if is_internal_ip(ip):
            raise SSRFBlockedError(f"URL resolves to internal/blocked IP: {ip}")
        if not safe_ip:
            safe_ip = ip
            
    # Fix #2: Return the validated IP so the caller can pin the connection
    return safe_ip
