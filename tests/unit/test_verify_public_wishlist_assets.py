"""Release verifier refuses stale/wrong asset responses and misleading shells."""
import dataclasses
import hashlib
import json
from pathlib import Path
import runpy
import subprocess

import pytest

MODULE = runpy.run_path(str(Path(__file__).resolve().parents[2] / 'scripts/verify-public-wishlist-assets.py'))
Response = MODULE['Response']
Error = MODULE['VerificationError']
EXPECTED = MODULE['expected_assets']
VERIFY = MODULE['verify_release']
LOGIN = MODULE['LOGIN']
PREFIX = MODULE['PREFIX']
ICON = MODULE['ICON']
SOURCE = Path(__file__).resolve().parents[2]
POLICY = "default-src 'self'; style-src 'self' 'unsafe-inline' https://fonts.googleapis.com; font-src 'self' https://fonts.gstatic.com; script-src 'self'; img-src 'self' data: https:;"


@pytest.fixture
def exact():
    return EXPECTED(lambda path: (SOURCE / path).read_bytes())


def fixture(exact):
    core = [x for x in exact if x.tag]
    tags = [f'<script src="{a.path}" integrity="{a.sri}" crossorigin="anonymous"></script>' if a.tag == 'script' else
            f'<link rel="stylesheet" href="{a.path}" integrity="{a.sri}" crossorigin="anonymous">' for a in core]
    login_body = ('<html><head>' + ''.join(tags) + '<link rel="stylesheet" href="https://fonts.googleapis.com/css2?x">'
                  '<script src="/static/js/theme.js"></script></head><body></body></html>').encode()
    values = {LOGIN: Response(200, {'content-type': 'text/html; charset=utf-8', 'content-security-policy': POLICY}, login_body)}
    for a in exact:
        values[a.path] = Response(200, {'content-type': sorted(a.media_types)[0]}, a.data)
    calls = []
    def request(path):
        calls.append(path)
        return values[path]
    return values, calls, request


def test_all_six_exact_bytes_and_browser_font_queries(exact):
    values, calls, request = fixture(exact)
    result = VERIFY(request, exact)
    assert calls == [LOGIN] + [a.path for a in exact]
    assert len(result['assets']) == 6
    assert {r['sha256'] for r in result['assets']} == {hashlib.sha256(a.data).hexdigest() for a in exact}
    assert sum('?' in x for x in calls) == 2
    assert all(MODULE['request_path_ok'](x) for x in calls)


@pytest.mark.parametrize('fault', ['status', 'mime', 'stale', 'redirect', 'truncated'])
@pytest.mark.parametrize('index', range(6))
def test_every_asset_must_match(exact, fault, index):
    values, calls, request = fixture(exact)
    a = exact[index]
    old = values[a.path]
    changes = {'status': {'status': 404}, 'mime': {'headers': {'content-type': 'text/html'}},
               'stale': {'body': b'stale'}, 'redirect': {'status': 302}, 'truncated': {'body': old.body[:-1]}}
    values[a.path] = dataclasses.replace(old, **changes[fault])
    with pytest.raises(Error):
        VERIFY(request, exact)
    assert calls[-1] == a.path


@pytest.mark.parametrize('fault', ['redirect','mime','missing-csp','external-script-csp','duplicate-csp','script-src-override',
                                  'font-csp','style-csp','missing-ref','duplicate-ref','wrong-sri','external-script',
                                  'inline-script','base','duplicate-attrs','external-stylesheet','unknown-vendor','wrong-tag','wrong-crossorigin','script-type','async-script','disabled-style','media-style','multiple-policy','duplicate-mime'])
def test_refuse_wrong_login_shell_without_fetching_assets(exact, fault):
    values, calls, request = fixture(exact)
    old = values[LOGIN]
    a = exact[0]
    body, headers, status = old.body, old.headers.copy(), old.status
    if fault == 'redirect': status = 302
    elif fault == 'mime': headers['content-type'] = 'text/plain'
    elif fault == 'missing-csp': headers.pop('content-security-policy')
    elif fault == 'external-script-csp': headers['content-security-policy'] = POLICY.replace("script-src 'self'", "script-src 'self' https://example.invalid")
    elif fault == 'duplicate-csp': headers['content-security-policy'] = POLICY + "script-src 'none';"
    elif fault == 'script-src-override': headers['content-security-policy'] = POLICY + "script-src-elem 'none';"
    elif fault == 'font-csp': headers['content-security-policy'] = POLICY.replace("font-src 'self'", "font-src 'none'")
    elif fault == 'style-csp': headers['content-security-policy'] = POLICY.replace("style-src 'self'", "style-src 'none'")
    elif fault == 'missing-ref': body = body.replace(a.path.encode(), b'/static/css/legacy.css')
    elif fault == 'duplicate-ref': body += f'<link rel="stylesheet" href="{a.path}" integrity="{a.sri}" crossorigin="anonymous">'.encode()
    elif fault == 'wrong-sri': body = body.replace(a.sri.encode(), b'sha384-not-current')
    elif fault == 'external-script': body += b'<script src="https://example.invalid/script.js"></script>'
    elif fault == 'inline-script': body += b'<script>alert(1)</script>'
    elif fault == 'base': body += b'<base href="https://example.invalid/">'
    elif fault == 'duplicate-attrs': body = body.replace(b'<link rel="stylesheet"', b'<link rel="stylesheet" rel="stylesheet"', 1)
    elif fault == 'external-stylesheet': body += b'<link rel="stylesheet" href="https://example.invalid/style.css">'
    elif fault == 'unknown-vendor': body += b'<script src="/static/vendor/unknown.js"></script>'
    elif fault == 'wrong-tag': body += f'<script src="{a.path}" integrity="{a.sri}" crossorigin="anonymous"></script>'.encode()
    elif fault == 'wrong-crossorigin': body = body.replace(b'crossorigin="anonymous"', b'crossorigin="use-credentials"', 1)
    elif fault == 'script-type': body = body.replace(b'<script src=', b'<script type="text/plain" src=', 1)
    elif fault == 'async-script': body = body.replace(b'<script src=', b'<script async src=', 1)
    elif fault == 'disabled-style': body = body.replace(b'<link rel=', b'<link disabled rel=', 1)
    elif fault == 'media-style': body = body.replace(b'<link rel=', b'<link media="print" rel=', 1)
    elif fault == 'multiple-policy': headers['content-security-policy'] = POLICY + ', ' + POLICY
    elif fault == 'duplicate-mime': headers['content-type'] = 'text/html; charset=utf-8, text/plain'
    values[LOGIN] = Response(status, headers, body)
    with pytest.raises(Error):
        VERIFY(request, exact)
    assert calls == [LOGIN]


@pytest.mark.parametrize('fault', ['missing-file','changed-file','changed-hash','changed-sri','missing-font','external-font','duplicate-font'])
def test_invalid_committed_manifest_css_or_asset_refuses(exact, fault):
    path = 'static/vendor/' + ICON
    def read(name):
        data = (SOURCE / name).read_bytes()
        if fault == 'missing-file' and name == path: raise Error('missing')
        if fault == 'changed-file' and name == path: return data + b' '
        if fault in ('changed-hash', 'changed-sri') and name.endswith('manifest.json'):
            manifest = json.loads(data)
            manifest['files'][ICON]['sha256' if fault == 'changed-hash' else 'integrity'] = 'x'
            return json.dumps(manifest).encode()
        if fault in ('missing-font','external-font','duplicate-font'):
            css = (SOURCE / path).read_bytes()
            if fault == 'missing-font': altered = css.replace(b'url("fonts/bootstrap-icons.woff?', b'url("fonts/not-bootstrap-icons.woff?')
            elif fault == 'external-font': altered = css.replace(b'url("fonts/', b'url("https://example.invalid/')
            else: altered = css.replace(b'bootstrap-icons.woff2?', b'bootstrap-icons.woff?')
            if name == path: return altered
            if name.endswith('manifest.json'):
                manifest = json.loads(data)
                manifest['files'][ICON]['sha256'] = hashlib.sha256(altered).hexdigest()
                manifest['files'][ICON]['integrity'] = MODULE['asset_sri'](altered)
                return json.dumps(manifest).encode()
        return data
    with pytest.raises(Error):
        EXPECTED(read)


@pytest.mark.parametrize('path', ['https://evil.invalid/login', '//evil.invalid/login', '/items', '/static/vendor/../private',
                                 '/static/vendor/bootstrap-icons/1.11.3/font/fonts/bootstrap-icons.woff?x=1',
                                 '/static/vendor/bootstrap-icons/1.11.3/font/fonts/bootstrap-icons.woff2', '/login?x=1'])
def test_noncanonical_request_path_rejected(path):
    assert not MODULE['request_path_ok'](path)
    with pytest.raises(Error): MODULE['fetch'](path)


@pytest.mark.parametrize('fault',[None,'challenge','duplicate-challenge','encoding','large','redirect'])
def test_transport_is_anonymous_bounded_and_does_not_follow_redirects(monkeypatch, fault):
    requests=[]
    class WebResponse:
        status = 302 if fault == 'redirect' else 200
        def getheaders(self):
            if fault == 'challenge': return [('CF-Mitigated','challenge')]
            if fault == 'duplicate-challenge': return [('CF-Mitigated','challenge'),('CF-Mitigated','challenge')]
            if fault == 'encoding': return [('Content-Encoding','gzip')]
            return [('Content-Type','text/css')]
        def read(self, limit):
            assert fault not in ('challenge','duplicate-challenge','encoding')
            assert limit == MODULE['MAX_BODY'] + 1
            return b'x'*limit if fault == 'large' else b'fixture'
    class Connection:
        def __init__(self, host, timeout): assert host == MODULE['HOST'] and timeout == 12
        def request(self, method, path, headers): requests.append((method,path,headers))
        def getresponse(self): return WebResponse()
        def close(self): requests.append('closed')
    monkeypatch.setattr(MODULE['http'].client,'HTTPSConnection',Connection)
    if fault in ('challenge','duplicate-challenge','encoding','large'):
        with pytest.raises(Error): MODULE['fetch'](LOGIN)
    else: assert MODULE['fetch'](LOGIN).status == (302 if fault == 'redirect' else 200)
    assert requests == [('GET',LOGIN,{'Accept-Encoding':'identity','User-Agent':'Wishlist-asset-release-verification/1.0'}),'closed']


def test_exact_commit_read_ignores_dirty_file_and_rejects_alias(tmp_path):
    def git(*args): return subprocess.check_output(['git','-C',str(tmp_path),*args]).decode().strip()
    git('init','-qb','main')
    file=tmp_path/'fixture.css'; file.write_bytes(b'old')
    git('add','fixture.css'); git('-c','user.name=Fixture','-c','user.email=fixture@example.invalid','commit','-qm','fixture')
    sha=git('rev-parse','HEAD'); file.write_bytes(b'new')
    assert MODULE['committed_bytes'](tmp_path,sha,'fixture.css') == b'old'
    for bad in ['HEAD','main','bad']:
        with pytest.raises(Error): MODULE['committed_bytes'](tmp_path,bad,'fixture.css')


# @spec GIV-CLM-032
def test_candidate_probe_checks_actual_flask_responses_without_public_network(app, monkeypatch):
    from config import ProductionConfig
    monkeypatch.setitem(app.config, 'SECURITY_HEADERS', ProductionConfig.SECURITY_HEADERS)
    def unexpected_network(*args, **kwargs):
        pytest.fail('candidate admission must never call public HTTPS')
    monkeypatch.setattr(MODULE['http'].client, 'HTTPSConnection', unexpected_network)
    result = MODULE['verify_candidate_assets'](app.test_client(), SOURCE)
    assert len(result['assets']) == 6
    assert {r['media_type'] for r in result['assets']} >= {'text/css', 'font/woff', 'font/woff2'}


@pytest.mark.parametrize('fault', ['mime', 'body', 'shell'])
def test_candidate_probe_refuses_real_client_response_regression(app, monkeypatch, fault):
    from config import ProductionConfig
    monkeypatch.setitem(app.config, 'SECURITY_HEADERS', ProductionConfig.SECURITY_HEADERS)
    client = app.test_client()
    original = client.get
    def changed(path, **kwargs):
        response = original(path, **kwargs)
        if fault == 'mime' and '.woff2?' in path:
            response.headers['Content-Type'] = 'application/octet-stream'
        elif fault == 'body' and '.woff2?' in path:
            response.direct_passthrough = False
            response.set_data(b'wrong bytes')
        elif fault == 'shell' and path == '/login':
            response.headers['Content-Security-Policy'] = "script-src 'none'"
        return response
    monkeypatch.setattr(client, 'get', changed)
    with pytest.raises(Error):
        MODULE['verify_candidate_assets'](client, SOURCE)
