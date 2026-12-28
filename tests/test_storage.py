"""云空间配额：注册用户可上传、游客不可，超限被拒绝，删除资料后额度释放。"""
from fastapi.testclient import TestClient

from app.config import get_settings
from app.main import app


def _token(client: TestClient, username: str) -> str:
    created = client.post('/api/auth/register', json={'username': username, 'password': 'secret123'})
    assert created.status_code == 201, created.text
    return created.json()['token']


def test_space_quota(tmp_path, monkeypatch):
    settings = get_settings()
    monkeypatch.setattr(settings, 'data_dir', tmp_path)
    monkeypatch.setattr(settings, 'db_path', tmp_path / 'app.db')
    monkeypatch.setattr(settings, 'quota_bytes', 30)  # 压到 30 字节，便于构造超限
    with TestClient(app) as client:
        auth = {'Authorization': 'Bearer ' + _token(client, 'owner')}
        course = client.post('/api/courses', json={'name': '语文'}, headers=auth).json()['id']
        headers = {'X-Course-Id': course, **auth}

        # 游客没有额度，也不能上传
        guest = client.post('/api/auth/guest').json()
        guest_auth = {'Authorization': 'Bearer ' + guest['token']}
        guest_course = client.post('/api/courses', json={'name': '游客课程'}, headers=guest_auth).json()['id']
        guest_headers = {'X-Course-Id': guest_course, **guest_auth}
        assert client.get('/api/storage', headers=guest_headers).json()['can_upload'] is False
        assert client.post('/api/documents/upload', headers=guest_headers,
                           files={'file': ('a.txt', b'abc')}).status_code == 403

        # 注册用户上传成功后按原始文件大小计费，且服务器不保留原件
        payload = b'hello world'
        upload = client.post('/api/documents/upload', headers=headers, files={'file': ('lesson.txt', payload)})
        assert upload.is_success, upload.text
        space = client.get('/api/storage', headers=headers).json()
        assert space == {'used': len(payload), 'quota': 30, 'remaining': 30 - len(payload), 'can_upload': True}
        assert not (tmp_path / 'courses' / course / 'uploads').exists()

        # 超出额度：拒绝上传并提示剩余额度
        over = client.post('/api/documents/upload', headers=headers, files={'file': ('more.txt', b'x' * 50)})
        assert over.status_code == 413
        assert '云空间不足' in over.json()['detail']

        # 删除资料后额度立即释放
        assert client.delete(f"/api/documents/{upload.json()['doc_id']}", headers=headers).is_success
        assert client.get('/api/storage', headers=headers).json()['used'] == 0
