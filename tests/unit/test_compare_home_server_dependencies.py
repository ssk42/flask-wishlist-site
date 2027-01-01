"""Dependency inventory comparison uses immutable isolated runtime images."""
import json
from pathlib import Path
import runpy
import subprocess

import pytest

MODULE = runpy.run_path(str(Path(__file__).resolve().parents[2] / 'scripts/compare-home-server-dependencies.py'))
Error = MODULE['ComparisonError']
BEFORE = 'sha256:' + '1' * 64
AFTER = 'sha256:' + '2' * 64


def fake_inventory(packages):
    return json.dumps([{'name': name, 'version': version} for name, version in packages]).encode()


def fixture_capture(*, platform='linux/amd64', other_platform=None, invalid_id=False, before=(), after=()):
    calls = []
    def capture(*args):
        calls.append(args)
        if args[:2] == ('docker','image'):
            image = args[-1]
            observed = AFTER if invalid_id and image == BEFORE else image
            current_platform = other_platform if image == AFTER and other_platform else platform
            return f'{observed} {current_platform}\n'.encode()
        assert args == ('docker','run','--rm','--network','none','--pull','never','--no-healthcheck',
                        '--entrypoint','python',args[10],'-m','pip','list','--format=json','--disable-pip-version-check')
        return fake_inventory(before if args[10] == BEFORE else after)
    return capture, calls


def test_reports_stable_normalized_package_changes_without_private_metadata():
    capture,calls = fixture_capture(before=[('Flask','3.1.3'),('some_pkg','1.0'),('Removed','1.2')],
                                    after=[('flask','3.1.3'),('some-pkg','2.0'),('Added','0.1')])
    result = MODULE['compare_images'](BEFORE, AFTER, capture)
    assert result == {'before': BEFORE, 'after': AFTER, 'platform': 'linux/amd64', 'before_count': 3, 'after_count': 3,
                      'added': [{'name':'added','version':'0.1'}], 'removed':[{'name':'removed','version':'1.2'}],
                      'changed':[{'name':'some-pkg','before':'1.0','after':'2.0'}]}
    assert len(calls) == 4
    assert all('--env-file' not in c and '--mount' not in c and '-v' not in c for c in calls)


def test_identical_image_reads_inventory_once():
    capture,calls = fixture_capture(before=[('Flask','3.1.3')])
    result = MODULE['compare_images'](BEFORE, BEFORE, capture)
    assert not (result['added'] or result['removed'] or result['changed'])
    assert len(calls) == 2


@pytest.mark.parametrize('bad', ['latest','home-server-flask_app','sha256:'+'1'*63,'sha256:'+'G'*64,'--help'])
def test_rejects_tags_short_ids_and_flags_before_docker(bad):
    capture,calls = fixture_capture()
    with pytest.raises(Error): MODULE['compare_images'](bad, AFTER, capture)
    assert not calls


@pytest.mark.parametrize('platform, other_platform, invalid_id', [('linux/amd64','linux/arm64',False),('windows/amd64',None,False),('linux/amd64',None,True)])
def test_rejects_wrong_image_or_platform_before_running_inventory(platform,other_platform,invalid_id):
    capture,calls = fixture_capture(platform=platform,other_platform=other_platform,invalid_id=invalid_id)
    with pytest.raises(Error): MODULE['compare_images'](BEFORE, AFTER, capture)
    assert not any(c[1]=='run' for c in calls)


@pytest.mark.parametrize('data',[b'not JSON',b'{}',b'[]',b'[{}]',b'[{"name":"x","version":"https://secret.invalid"}]',
                                b'[{"name":"some_pkg","version":"1"},{"name":"some-pkg","version":"2"}]',
                                b'[{"name":"x","version":"1","direct_url":"private"}]'])
def test_rejects_malformed_or_ambiguous_inventory(data):
    with pytest.raises(Error): MODULE['parse_inventory'](data)


def test_command_failure_does_not_echo_stderr(monkeypatch):
    def fail(*args,**kwargs):
        raise subprocess.CalledProcessError(1,args[0],stderr=b'PRIVATE_ENV_FIELD')
    monkeypatch.setattr(MODULE['subprocess'],'run',fail)
    with pytest.raises(Error) as exc: MODULE['capture']('docker','run')
    assert 'PRIVATE_ENV_FIELD' not in str(exc.value)
