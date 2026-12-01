"""Outbound connection guard for LLM endpoints (server-side request forgery protection).

Policy:
* Built-in provider hosts (api.openai.com, ...) are always permitted.
* An endpoint configured by the server administrator (environment) is trusted: loopback and private addresses are allowed,
  so a local Ollama/LM Studio can be the server default.
* End users cannot supply endpoints (configuration is server-side only). The strict untrusted policy remains available and
  tested (allowlist / loopback / private flags) for any future caller that is not the administrator.
* Never permitted, for anyone: link-local / cloud-metadata ranges (169.254.0.0/16, fe80::/10, fd00:ec2::254, 100.100.100.200),
  unspecified, multicast and reserved addresses, and the metadata host names.
* Checks happen at connection time on the resolved addresses, and the connection is pinned to the checked address (TLS still
  verifies the original host name via SNI), so DNS rebinding cannot swap in an internal address. Redirects are never followed.
"""
import ipaddress, socket
from dataclasses import dataclass, field
from urllib.parse import urlsplit

import httpx

from app.llm.errors import LLMError
from app.llm.profiles import BUILTIN_HOSTS

ALWAYS_BLOCKED = [ipaddress.ip_network(n) for n in (
    '0.0.0.0/8', '169.254.0.0/16', '100.100.100.200/32', '224.0.0.0/4', '240.0.0.0/4', '255.255.255.255/32',
    '::/128', 'fe80::/10', 'fd00:ec2::254/128', 'ff00::/8')]
BLOCKED_NAMES = {'metadata.google.internal', 'metadata', 'instance-data', 'metadata.azure.com'}
PRIVATE = [ipaddress.ip_network(n) for n in ('10.0.0.0/8', '172.16.0.0/12', '192.168.0.0/16', '100.64.0.0/10', 'fc00::/7')]


@dataclass(frozen=True)
class EndpointPolicy:
    trusted: bool = False                         # administrator-configured endpoint
    allow_loopback: bool = False
    allow_private: bool = False
    allowed_hosts: frozenset = field(default_factory=frozenset)


def policy_for(trusted: bool) -> EndpointPolicy:
    """Endpoints come only from server configuration (administrator-trusted). Untrusted callers get the strict policy."""
    return EndpointPolicy(trusted=True, allow_loopback=True, allow_private=True) if trusted else EndpointPolicy()


def _host_allowed(host: str, allowed: frozenset) -> bool:
    return any(host == a or (a.startswith('*.') and host.endswith(a[1:])) for a in allowed)


def _is_loopback_name(host: str) -> bool:
    return host == 'localhost' or host.endswith('.localhost')


def validate_base_url(url: str, policy: EndpointPolicy) -> str:
    """Static checks before any connection. Returns the normalised URL (no trailing slash)."""
    try:
        u = urlsplit(url.strip())
    except ValueError:
        raise LLMError('LLM_ENDPOINT_BLOCKED', 'The endpoint URL is not valid.')
    host = (u.hostname or '').lower()
    if u.scheme not in ('http', 'https') or not host:
        raise LLMError('LLM_ENDPOINT_BLOCKED', 'The endpoint must be an http(s) URL with a host name.')
    if u.username or u.password or u.query or u.fragment:
        raise LLMError('LLM_ENDPOINT_BLOCKED', 'The endpoint URL must not contain credentials, a query string or a fragment.')
    if host in BLOCKED_NAMES:
        raise LLMError('LLM_ENDPOINT_BLOCKED', 'Cloud metadata endpoints are never permitted.')
    literal = _ip_literal(host)
    if literal is not None:
        lit4 = getattr(literal, 'ipv4_mapped', None) or literal
        if any(lit4 in n for n in ALWAYS_BLOCKED) or lit4.is_multicast or lit4.is_unspecified or lit4.is_reserved:
            raise LLMError('LLM_ENDPOINT_BLOCKED', 'Link-local, metadata and reserved addresses are never permitted.')
    local = _is_loopback_name(host) or (literal is not None and (literal.is_loopback or any(literal in n for n in PRIVATE)))
    if not policy.trusted and host not in BUILTIN_HOSTS:
        allowed = _host_allowed(host, policy.allowed_hosts)
        loopback_ok = policy.allow_loopback and (_is_loopback_name(host) or (literal is not None and literal.is_loopback))
        if not (allowed or loopback_ok):
            raise LLMError('LLM_ENDPOINT_BLOCKED', f'The endpoint host "{host}" is not on the administrator allowlist '
                           'for untrusted callers.')
    if u.scheme == 'http' and not local and not policy.trusted:
        raise LLMError('LLM_ENDPOINT_BLOCKED', 'Remote endpoints must use https (plain http is accepted only for local addresses).')
    return url.strip().rstrip('/')


def _ip_literal(host: str):
    try:
        return ipaddress.ip_address(host.strip('[]'))
    except ValueError:
        return None


def check_address(ip: ipaddress._BaseAddress, host: str, policy: EndpointPolicy) -> None:
    if getattr(ip, 'ipv4_mapped', None): ip = ip.ipv4_mapped
    if any(ip in n for n in ALWAYS_BLOCKED) or ip.is_multicast or ip.is_unspecified or ip.is_reserved:
        raise LLMError('LLM_ENDPOINT_BLOCKED', f'"{host}" resolves to a blocked address range (link-local, metadata or reserved).')
    if ip.is_loopback and not policy.allow_loopback:
        raise LLMError('LLM_ENDPOINT_BLOCKED', f'"{host}" resolves to a loopback address, which is not permitted here.')
    if (any(ip in n for n in PRIVATE) or (ip.is_private and not ip.is_loopback)) and not policy.allow_private:
        raise LLMError('LLM_ENDPOINT_BLOCKED', f'"{host}" resolves to a private network address, which is not permitted here.')


def resolve(host: str, port: int) -> list[str]:
    lit = _ip_literal(host)
    if lit is not None: return [str(lit)]
    try:
        infos = socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)
    except socket.gaierror:
        raise LLMError('LLM_CONNECTION_FAILED', f'The host "{host}" could not be resolved.')
    return list(dict.fromkeys(i[4][0] for i in infos))


class GuardedTransport(httpx.BaseTransport):
    """Resolves, checks every address, then connects to the checked address only."""

    def __init__(self, policy: EndpointPolicy, inner: httpx.BaseTransport | None = None, resolver=resolve):
        self.policy, self.inner, self.resolver = policy, inner or httpx.HTTPTransport(retries=0), resolver

    def handle_request(self, request: httpx.Request) -> httpx.Response:
        host = request.url.host
        port = request.url.port or (443 if request.url.scheme == 'https' else 80)
        if host.lower() in BLOCKED_NAMES:
            raise LLMError('LLM_ENDPOINT_BLOCKED', 'Cloud metadata endpoints are never permitted.')
        addrs = self.resolver(host, port)
        if not addrs: raise LLMError('LLM_CONNECTION_FAILED', f'The host "{host}" did not resolve.')
        for a in addrs: check_address(ipaddress.ip_address(a), host, self.policy)
        ip = addrs[0]
        if ip != host:
            request.headers['Host'] = host if request.url.port is None else f'{host}:{request.url.port}'
            if request.url.scheme == 'https': request.extensions = {**request.extensions, 'sni_hostname': host}
            request.url = request.url.copy_with(host=ip)
        return self.inner.handle_request(request)

    def close(self) -> None:
        self.inner.close()

