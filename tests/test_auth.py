"""账号体系与数据隔离的安全回归测试。"""
from fastapi.testclient import TestClient

from app.config import get_settings
from app.main import app


def _headers(token: str) -> dict:
    return {'Authorization': 'Bearer ' + token}


def _register(client: TestClient, username: str) -> dict:
    response = client.post('/api/auth/register', json={'username': username, 'password': 'secret123'})
    assert response.status_code == 201, response.text
    return response.json()


def test_auth_and_isolation(tmp_path, monkeypatch):
    settings = get_settings()
    monkeypatch.setattr(settings, 'data_dir', tmp_path)
    monkeypatch.setattr(settings, 'db_path', tmp_path / 'app.db')
    with TestClient(app) as client:
        # 注册 / 登录
        alice = _register(client, 'alice')
        assert alice['user']['is_guest'] is False
        assert 'secret123' not in alice['token']  # 令牌不含明文口令
        assert client.post('/api/auth/register', json={'username': 'ALICE', 'password': 'secret123'}).status_code == 409
        assert client.post('/api/auth/register', json={'username': 'bob', 'password': '123'}).status_code == 422
        assert client.post('/api/auth/login', json={'username': 'alice', 'password': 'secret123'}).status_code == 200
        assert client.post('/api/auth/login', json={'username': 'alice', 'password': 'nope'}).status_code == 401

        # 未登录 / 伪造令牌一律 401
        assert client.get('/api/courses').status_code == 401
        assert client.get('/api/courses', headers=_headers('a.b')).status_code == 401

        # 游客身份
        guest = client.post('/api/auth/guest').json()
        assert guest['user']['is_guest'] is True

        # 用户之间课程互相不可见、不可改
        alice_course = client.post('/api/courses', json={'name': '线性代数'}, headers=_headers(alice['token'])).json()['id']
        bob = _register(client, 'bob')
        bob_courses = [c['id'] for c in client.get('/api/courses', headers=_headers(bob['token'])).json()]
        assert alice_course not in bob_courses and 'physics' in bob_courses
        assert client.get('/api/documents', headers={**_headers(bob['token']), 'X-Course-Id': alice_course}).status_code == 404
        assert client.patch(f'/api/courses/{alice_course}', json={'name': 'x'}, headers=_headers(bob['token'])).status_code == 403

        # 公共示例课程可读但不可写
        assert client.get('/api/documents', headers={**_headers(bob['token']), 'X-Course-Id': 'physics'}).status_code == 200
        assert client.post('/api/knowledge-points', json={'id': 'KP-X', 'name': 'x'},
                           headers={**_headers(bob['token']), 'X-Course-Id': 'physics'}).status_code == 403

        # 游客注册后原地升级，身份保留
        upgraded = client.post('/api/auth/register', json={'username': 'carol', 'password': 'secret123'},
                               headers=_headers(guest['token']))
        assert upgraded.status_code == 201
        assert upgraded.json()['user']['id'] == guest['user']['id']
        assert upgraded.json()['user']['is_guest'] is False
