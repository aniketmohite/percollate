"""Security of the provider layer: SSRF guard, server-side-only configuration, no secrets in responses or logs. Recorded wire
responses stand in for providers here; nothing in this file contacts a real provider."""
import ipaddress, json, logging

import httpx
import pytest

from app.llm import LLMError
from app.llm.netguard import EndpointPolicy, GuardedTransport, check_address, validate_base_url
from tests.llm_wire import Wire, encode

UNTRUSTED = EndpointPolicy(trusted=False)
SECRET = 'sk-user-SECRET-0123456789abcdef'


# ------------------------------------------------------------------ SSRF guard
@pytest.mark.parametrize('url', ['http://169.254.169.254/latest', 'https://metadata.google.internal/x', 'ftp://host/x', 'https://user:pw@api.example.com/v1',
                                 'https://evil.example.com/v1', 'http://10.0.0.5:8080/v1', 'https://api.openai.com/v1?x=1', 'http://localhost:11434/v1',
                                 'file:///etc/passwd', 'https://[::1]/v1'])
def test_untrusted_endpoint_urls_blocked(url):
    with pytest.raises(LLMError) as e:
        validate_base_url(url, UNTRUSTED)
    assert e.value.code == 'LLM_ENDPOINT_BLOCKED'


def test_endpoint_policy_allowlist_local_and_trusted():
    assert validate_base_url('https://api.openai.com/v1/', UNTRUSTED) == 'https://api.openai.com/v1'          # built-in host
    allow = EndpointPolicy(allowed_hosts=frozenset({'llm.corp.example', '*.gpu.example'}))
    assert validate_base_url('https://llm.corp.example/v1', allow) and validate_base_url('https://a.gpu.example/v1', allow)
    with pytest.raises(LLMError): validate_base_url('http://llm.corp.example/v1', allow)                     # remote must be https
    local = EndpointPolicy(allow_loopback=True)
    assert validate_base_url('http://localhost:11434/v1', local) and validate_base_url('http://127.0.0.1:1234/v1', local)
    with pytest.raises(LLMError): validate_base_url('http://192.168.1.20:11434/v1', local)                    # private needs allowlist
    assert validate_base_url('http://10.0.0.5:8080/v1', EndpointPolicy(trusted=True, allow_loopback=True, allow_private=True))
    with pytest.raises(LLMError): validate_base_url('http://169.254.169.254/v1', EndpointPolicy(trusted=True))  # metadata: never


@pytest.mark.parametrize('ip,policy,ok', [
    ('169.254.169.254', EndpointPolicy(trusted=True, allow_loopback=True, allow_private=True), False),
    ('fd00:ec2::254', EndpointPolicy(trusted=True, allow_loopback=True, allow_private=True), False),
    ('100.100.100.200', EndpointPolicy(trusted=True, allow_loopback=True, allow_private=True), False),
    ('::ffff:169.254.169.254', EndpointPolicy(trusted=True, allow_loopback=True, allow_private=True), False),
    ('127.0.0.1', UNTRUSTED, False), ('127.0.0.1', EndpointPolicy(allow_loopback=True), True),
    ('10.1.2.3', UNTRUSTED, False), ('192.168.0.9', EndpointPolicy(allow_private=True), True), ('0.0.0.0', EndpointPolicy(trusted=True), False),
    ('93.184.215.14', UNTRUSTED, True)])
def test_resolved_address_checks(ip, policy, ok):
    if ok: check_address(ipaddress.ip_address(ip), 'h', policy)
    else:
        with pytest.raises(LLMError): check_address(ipaddress.ip_address(ip), 'h', policy)


def test_dns_rebinding_and_pinning():
    w = Wire([httpx.Response(200, json={'ok': True})])
    # allowlisted host that resolves to the metadata address is blocked at connection time
    t = GuardedTransport(EndpointPolicy(allowed_hosts=frozenset({'llm.corp.example'})), w.transport(), resolver=lambda h, p: ['169.254.169.254'])
    with pytest.raises(LLMError):
        httpx.Client(transport=t).get('https://llm.corp.example/v1/models')
    assert w.requests == []
    t = GuardedTransport(UNTRUSTED, w.transport(), resolver=lambda h, p: ['93.184.215.14', '10.0.0.1'])     # any bad address -> refuse
    with pytest.raises(LLMError): httpx.Client(transport=t).get('https://api.openai.com/v1/models')
    t = GuardedTransport(UNTRUSTED, w.transport(), resolver=lambda h, p: ['93.184.215.14'])
    httpx.Client(transport=t).get('https://api.openai.com/v1/models')
    r = w.requests[0]
    assert '93.184.215.14' in r['url'] and r['host'] == 'api.openai.com' and r['sni'] == 'api.openai.com'   # connect to checked IP, TLS name kept


# ------------------------------------------------------------------ server-side configuration only
class _Capture(logging.Handler):
    def __init__(self): super().__init__(logging.DEBUG); self.lines = []
    def emit(self, record): self.lines.append(self.format(record))


def _server(monkeypatch, provider='openai', model='server-model', key=SECRET):
    from app.core.config import get_settings
    monkeypatch.setenv('PERCOLLATE_LLM_PROVIDER', provider); monkeypatch.setenv('PERCOLLATE_LLM_MODEL', model)
    if key: monkeypatch.setenv('PERCOLLATE_LLM_API_KEY', key)
    get_settings.cache_clear()


def test_provider_model_and_key_come_only_from_server_environment(client, monkeypatch):
    from app.llm.settings_store import server_config
    from app.services.ai import provider_for_user
    uid = client.post('/api/auth/register', json={'email': 'env@example.com', 'password': 'password-123'}).json()['id']
    with pytest.raises(LLMError) as e: provider_for_user(uid)                       # provider "none" -> unavailable, clear message
    assert e.value.code == 'LLM_UNAVAILABLE' and 'PERCOLLATE_LLM_PROVIDER' in e.value.message
    _server(monkeypatch)
    cfg = server_config()
    assert (cfg.provider, cfg.model, cfg.api_key, cfg.trusted_endpoint) == ('openai', 'server-model', SECRET, True)
    p, caps, pricing = provider_for_user(uid)
    assert p.provider_id == 'openai' and p.model == 'server-model' and caps is None and pricing is None
    monkeypatch.setenv('PERCOLLATE_LLM_PROVIDER', 'anthropic'); monkeypatch.setenv('PERCOLLATE_LLM_MODEL', 'claude-opus-5-5')
    from app.core.config import get_settings; get_settings.cache_clear()
    cfg = server_config()                                                            # same variables for another provider
    assert (cfg.provider, cfg.model, cfg.api_key) == ('anthropic', 'claude-opus-5-5', SECRET)


def test_provider_specific_key_variables_are_not_read(client, monkeypatch):
    from app.core.config import get_settings
    from app.llm.settings_store import server_config
    monkeypatch.setenv('PERCOLLATE_LLM_PROVIDER', 'openai'); monkeypatch.setenv('PERCOLLATE_LLM_MODEL', 'm')
    monkeypatch.delenv('PERCOLLATE_LLM_API_KEY', raising=False)
    monkeypatch.setenv('OPENAI_API_KEY', 'sk-legacy-name-0123456789'); get_settings.cache_clear()
    assert server_config().api_key is None                                           # value of a legacy variable is never used
    r = client.get('/api/readiness')
    d = r.json()['ai_assistant']
    assert d['available'] is False and 'found OPENAI_API_KEY, rename it to PERCOLLATE_LLM_API_KEY' in d['detail']
    assert 'sk-legacy' not in r.text


def test_no_user_facing_ai_settings_and_key_never_exposed(two_users, monkeypatch):
    a, b = two_users
    _server(monkeypatch)
    cap = _Capture(); root = logging.getLogger(); root.addHandler(cap); old = root.level; root.setLevel(logging.DEBUG)
    try:
        for method, url in (('get', '/api/ai/settings'), ('put', '/api/ai/settings'), ('post', '/api/ai/test'), ('get', '/api/ai/providers')):
            assert getattr(a, method)(url).status_code in (404, 405)                    # users cannot choose providers, models or keys
        r = a.get('/api/readiness')
        assert r.json()['ai_assistant'] == {'available': True, 'scope': 'server configuration', 'provider': 'openai',
                                            'provider_label': 'OpenAI', 'model': 'server-model', 'detail': 'configured'}
        texts = [r.text] + [x.get(u).text for x in (a, b) for u in ('/api/auth/me', '/api/projects', '/api/readiness')]
        assert all(SECRET not in t and SECRET[:12] not in t for t in texts)
    finally:
        root.removeHandler(cap); root.setLevel(old)
    assert SECRET not in '\n'.join(cap.lines)


def test_incomplete_server_configuration_is_reported_not_guessed(client, monkeypatch):
    _server(monkeypatch, model='', key=None)
    d = client.get('/api/readiness').json()['ai_assistant']
    assert d['available'] is False and 'PERCOLLATE_LLM_MODEL' in d['detail'] and 'PERCOLLATE_LLM_API_KEY' in d['detail']
    _server(monkeypatch, provider='openai_compatible', model='m', key=None)
    assert 'PERCOLLATE_LLM_BASE_URL' in client.get('/api/readiness').json()['ai_assistant']['detail']


def test_admin_check_reports_configuration_without_secret(env, monkeypatch):
    import io, contextlib
    from app.llm import check
    _server(monkeypatch, key=None)
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf): code = check.main(['--no-probe'])
    assert code == 2 and 'incomplete: missing API key' in buf.getvalue()
    _server(monkeypatch, provider='openai', model='m', key=SECRET)
    from app.llm import factory
    monkeypatch.setattr(check, 'build_provider', lambda cfg: factory.build_provider(cfg, transport=Wire([httpx.Response(200, json={'data': [{'id': 'm'}]})]).transport(),
                                                                                    resolver=lambda h, p: ['93.184.215.14']))
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf): code = check.main(['--no-probe'])
    assert code == 0 and '"configured_model_listed": true' in buf.getvalue() and SECRET not in buf.getvalue()


def test_agent_refuses_model_without_tool_calling(client, tmp_path):
    from app.llm import Capabilities, Capability, MockProvider
    from tests.test_agent import prepare
    client.post('/api/auth/register', json={'email': 'nt@example.com', 'password': 'password-123'})
    pid, sid, base = prepare(client, tmp_path)
    caps = Capabilities(text=Capability(supported=True, source='probe'), tools=Capability(supported=False, source='probe', detail='text only'))
    client.app.state.llm_provider_factory = lambda uid=None: (MockProvider([], capabilities=caps), caps, None)
    r = client.post(f'{base}/agent', json={'question': 'Explain the model'})
    assert r.status_code == 422 and r.json()['error']['code'] == 'LLM_UNSUPPORTED_CAPABILITY' and 'tool-capable' in r.json()['error']['message']
    assert client.get(f'{base}/semantic').status_code == 200                                                # deterministic still fine


def test_standard_variables_from_dotenv_and_hermetic_switch(tmp_path, monkeypatch):
    from app.core import config
    f = tmp_path / '.env'; f.write_text('PERCOLLATE_LLM_API_KEY=sk-from-dotenv-0123456789\nPERCOLLATE_LLM_PROVIDER=openai\n')
    monkeypatch.setattr(config, 'ENV_FILES', (f,))
    monkeypatch.delenv('PERCOLLATE_LLM_API_KEY', raising=False)
    monkeypatch.delenv('PERCOLLATE_IGNORE_DOTENV', raising=False)
    assert config.Settings(_env_file=(f,)).llm_api_key == 'sk-from-dotenv-0123456789'      # typed settings load it from .env
    assert config.env_value('PERCOLLATE_LLM_API_KEY') == 'sk-from-dotenv-0123456789'
    monkeypatch.setenv('PERCOLLATE_LLM_API_KEY', 'sk-from-env-0123456789')                 # the real environment wins
    assert config.env_value('PERCOLLATE_LLM_API_KEY') == 'sk-from-env-0123456789'
    monkeypatch.delenv('PERCOLLATE_LLM_API_KEY'); monkeypatch.setenv('PERCOLLATE_IGNORE_DOTENV', '1')
    assert config.env_value('PERCOLLATE_LLM_API_KEY') is None                               # tests never read your .env
    assert config.env_value('PERCOLLATE_LLM_API_KEY', force_dotenv=True) == 'sk-from-dotenv-0123456789'   # unless a live suite asks
