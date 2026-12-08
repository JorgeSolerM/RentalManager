"""PWA assets use the existing origin boundary, not a bypass for installation."""
import json
import struct
from pathlib import Path

import pytest
from fastapi import FastAPI
from fastapi.staticfiles import StaticFiles
from fastapi.testclient import TestClient

from tests.integration.test_admin_remote_security import key, config, verifier, signed
from backend.core.admin_security import AdminSecurityMiddleware

ROOT = Path(__file__).resolve().parents[2]
ASSETS = ROOT / 'backend/static/pwa'


def app(config, key):
    result = FastAPI()
    result.mount('/static/pwa', StaticFiles(directory=ASSETS))
    result.add_middleware(AdminSecurityMiddleware, config=config, verifier=verifier(config, key))
    return result


@pytest.mark.parametrize('name', ['admin.webmanifest', 'admin-pwa.js', 'admin-pwa.css',
    'icon-192-v1.png', 'icon-512-v1.png', 'maskable-192-v1.png',
    'maskable-512-v1.png', 'apple-touch-180-v1.png'])
def test_assets_require_jwt_and_are_never_stored(config, key, name):
    with TestClient(app(config, key), base_url='https://admin.example.test', client=('127.0.0.1',1234), headers={'X-Forwarded-Proto':'https'}) as client:
        path = '/static/pwa/' + name
        assert client.get(path).status_code == 401
        headers = {'Cf-Access-Jwt-Assertion': signed(key)}
        response = client.get(path, headers=headers)
        assert response.status_code == 200
        if name.endswith('.webmanifest'):
            assert 'application/manifest+json' in response.headers['content-type']
        assert {'private', 'no-store'} <= set(response.headers['cache-control'].split(', '))
        assert "default-src 'self'" in response.headers['content-security-policy']
        assert client.post(path, headers=headers).status_code == 403
        assert client.get(path, headers={'Cf-Access-Jwt-Assertion': signed(key, aud='wrong')}).status_code == 401
        assert client.get(path, headers={'Cf-Access-Jwt-Assertion': signed(key, exp=1)}).status_code == 401


def test_manifest_and_raster_dimensions():
    manifest = json.loads((ASSETS / 'admin.webmanifest').read_text())
    assert manifest['start_url'] == '/gantt/'
    assert manifest['id'] == '/?app=rentalmanager'
    assert manifest['scope'] == '/'  # Same origin only; public app has separate static root.
    assert manifest['display'] == 'standalone'
    assert manifest['orientation'] == 'any'
    for icon in manifest['icons']:
        raw = (ASSETS / icon['src']).read_bytes()
        assert raw[:8] == b'\x89PNG\r\n\x1a\n'
        size = int(icon['sizes'].split('x')[0])
        assert struct.unpack('>II', raw[16:24]) == (size, size)
    assert struct.unpack('>II', (ASSETS / 'apple-touch-180-v1.png').read_bytes()[16:24]) == (180, 180)


def test_no_worker_storage_or_external_identity_in_manifest():
    script = (ASSETS / 'admin-pwa.js').read_text(encoding='utf8')
    for forbidden in ('serviceWorker.register', 'localStorage', 'sessionStorage',
                      'indexedDB', 'caches.open', 'fetch(', 'XMLHttpRequest'):
        assert forbidden not in script
    manifest = (ASSETS / 'admin.webmanifest').read_text()
    assert 'https://' not in manifest
    assert 'push' not in manifest
    assert not list(ASSETS.glob('*worker*'))
