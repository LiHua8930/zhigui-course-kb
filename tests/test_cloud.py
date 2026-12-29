"""服务器云盘：手动同步课程为 zip、列表、下载、删除与账号隔离。"""
import io
import zipfile

from fastapi.testclient import TestClient

from app.config import get_settings
from app.main import app


def _register(client: TestClient, username: str) -> str:
    r = client.post('/api/auth/register', json={'username': username, 'password': 'secret123'})
    assert r.status_code == 201, r.text
    return r.json()['token']


def test_cloud_sync_download_delete_isolation(tmp_path, monkeypatch):
    settings = get_settings()
    monkeypatch.setattr(settings, 'data_dir', tmp_path)
    monkeypatch.setattr(settings, 'db_path', tmp_path / 'app.db')
    with TestClient(app) as client:
        token = _register(client, 'owner')
        auth = {'Authorization': 'Bearer ' + token}
        course = client.post('/api/courses', json={'name': '物理'}, headers=auth).json()['id']
        headers = {'X-Course-Id': course, **auth}
        up = client.post('/api/documents/upload', headers=headers,
                        files={'file': ('lesson.txt', b'newton first law')})
        assert up.is_success, up.text

        # 同步到云盘
        synced = client.post(f'/api/courses/{course}/cloud-sync', headers=auth)
        assert synced.status_code == 201, synced.text
        record = synced.json()
        assert record['size_bytes'] > 0
        assert record['filename'].endswith('.zip')

        listed = client.get('/api/cloud/files', headers=headers).json()
        assert len(listed['files']) == 1
        assert listed['used'] == record['size_bytes']
        assert listed['quota'] > 0
        assert listed['remaining'] == listed['quota'] - listed['used']
        assert listed['enforced'] is False

        # 下载：是合法 zip，且含教材文本与完整课程库
        dl = client.get(f"/api/cloud/files/{record['id']}/download", headers=headers)
        assert dl.status_code == 200, dl.text
        assert dl.headers['content-disposition'].find('.zip') > 0
        with zipfile.ZipFile(io.BytesIO(dl.content)) as zf:
            names = zf.namelist()
            assert any(n.startswith('教材/') for n in names)
            assert '课程数据库.db' in names
            assert '结构化数据/knowledge_points.json' in names

        # 另一个注册用户：列表为空，下载/删除均 404（账号隔离）
        token2 = _register(client, 'other')
        auth2 = {'Authorization': 'Bearer ' + token2}
        course2 = client.post('/api/courses', json={'name': '另一门'}, headers=auth2).json()['id']
        headers2 = {'X-Course-Id': course2, **auth2}
        assert client.get('/api/cloud/files', headers=headers2).json()['files'] == []
        assert client.get(f"/api/cloud/files/{record['id']}/download", headers=headers2).status_code == 404
        assert client.delete(f"/api/cloud/files/{record['id']}", headers=headers2).status_code == 404

        # 本人删除后列表为空，文件也已从磁盘移除
        assert client.delete(f"/api/cloud/files/{record['id']}", headers=headers).is_success
        assert client.get('/api/cloud/files', headers=headers).json()['files'] == []
        me_id = client.get('/api/auth/me', headers=auth).json()['user']['id']
        assert list((tmp_path / 'cloud' / me_id).glob('*.zip')) == []

        # 游客不能使用云盘
        guest = client.post('/api/auth/guest').json()
        gauth = {'Authorization': 'Bearer ' + guest['token']}
        gc = client.post('/api/courses', json={'name': '游客课'}, headers=gauth).json()['id']
        gheaders = {'X-Course-Id': gc, **gauth}
        assert client.get('/api/cloud/files', headers=gheaders).status_code == 403
        assert client.post(f'/api/courses/{gc}/cloud-sync', headers=gauth).status_code == 403
