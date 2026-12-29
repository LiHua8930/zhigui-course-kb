"""空间统计：注册用户可上传、游客不可；配额仅展示，超限也不拦截。"""
from fastapi.testclient import TestClient

from app.config import get_settings
from app.main import app


def _token(client: TestClient, username: str) -> str:
    created = client.post('/api/auth/register', json={'username': username, 'password': 'secret123'})
    assert created.status_code == 201, created.text
    return created.json()['token']


def test_storage_not_enforced(tmp_path, monkeypatch):
    settings = get_settings()
    monkeypatch.setattr(settings, 'data_dir', tmp_path)
    monkeypatch.setattr(settings, 'db_path', tmp_path / 'app.db')
    monkeypatch.setattr(settings, 'quota_bytes', 30)  # 压到 30 字节，验证配额不再拦截
    with TestClient(app) as client:
        auth = {'Authorization': 'Bearer ' + _token(client, 'owner')}
        course = client.post('/api/courses', json={'name': '语文'}, headers=auth).json()['id']
        headers = {'X-Course-Id': course, **auth}

        # 游客可在服务器本地试用（上传），但不能使用云盘
        guest = client.post('/api/auth/guest').json()
        guest_auth = {'Authorization': 'Bearer ' + guest['token']}
        guest_course = client.post('/api/courses', json={'name': '游客课程'}, headers=guest_auth).json()['id']
        guest_headers = {'X-Course-Id': guest_course, **guest_auth}
        guest_space = client.get('/api/storage', headers=guest_headers).json()
        assert guest_space['can_upload'] is True
        assert guest_space['can_cloud'] is False
        assert guest_space['enforced'] is False
        guest_up = client.post('/api/documents/upload', headers=guest_headers,
                               files={'file': ('guest.txt', b'guest local trial')})
        assert guest_up.is_success, guest_up.text

        # 注册用户上传成功，按原始文件大小累计，且服务器不保留原件
        payload = b'hello world'
        upload = client.post('/api/documents/upload', headers=headers, files={'file': ('lesson.txt', payload)})
        assert upload.is_success, upload.text
        space = client.get('/api/storage', headers=headers).json()
        assert space['can_upload'] is True
        assert space['can_cloud'] is True
        assert space['enforced'] is False
        assert space['used'] == len(payload)
        assert space['quota'] == 30
        assert space['local'] >= 0
        assert not (tmp_path / 'courses' / course / 'uploads').exists()

        # 累计大小超过参考额度：仍然允许上传，不返回 413
        over = client.post('/api/documents/upload', headers=headers,
                           files={'file': ('more.txt', b'x' * 50)})
        assert over.is_success, over.text
        assert client.get('/api/storage', headers=headers).json()['used'] == len(payload) + 50

        # 删除资料后累计用量立即释放
        assert client.delete(f"/api/documents/{upload.json()['doc_id']}", headers=headers).is_success
        assert client.get('/api/storage', headers=headers).json()['used'] == 50
