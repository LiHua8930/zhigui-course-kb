from fastapi.testclient import TestClient
from app.config import get_settings
from app.main import app


def _auth(client: TestClient, username: str) -> dict:
    """注册一个账号并返回带令牌的请求头。"""
    created = client.post('/api/auth/register', json={'username': username, 'password': 'secret123'})
    assert created.status_code == 201, created.text
    return {'Authorization': 'Bearer ' + created.json()['token']}


def test_course_isolation(tmp_path, monkeypatch):
    settings = get_settings()
    monkeypatch.setattr(settings, 'data_dir', tmp_path)
    monkeypatch.setattr(settings, 'db_path', tmp_path / 'app.db')
    with TestClient(app) as client:
        # 未登录不能访问课程接口
        assert client.get('/api/courses').status_code == 401

        auth = _auth(client, 'tester')
        assert client.get('/api/courses', headers=auth).json()[0]['id'] == 'physics'
        for name, term, detail in [('生物', '光合作用', '合成有机物'), ('数学', '导数', '瞬时变化率')]:
            created = client.post('/api/courses', json={'name': name}, headers=auth)
            assert created.status_code == 201
            headers = {'X-Course-Id': created.json()['id'], **auth}
            assert client.get('/api/stats', headers=headers).json()['counts']['documents'] == 0
            assert client.post('/api/seed', headers=headers).status_code == 403
            text = {'生物': '光合作用是绿色植物利用光能合成有机物并释放氧气的过程。', '数学': '导数是函数在某一点的瞬时变化率，表示曲线在该点的切线斜率。'}[name]
            upload = client.post('/api/documents/upload', headers=headers, files={'file': ('lesson.txt', text.encode())})
            assert upload.is_success, upload.text
            result = client.post('/api/qa/ask', headers=headers, json={'question': f'什么是{term}？'}).json()
            assert detail in result['answer'] and result['citations'], result
            assert not client.post('/api/qa/ask', headers=headers, json={'question': '牛顿第二定律是什么？'}).json()['citations']
        assert client.get('/api/stats', headers={'X-Course-Id': 'missing', **auth}).status_code == 404


def test_hide_public_course(tmp_path, monkeypatch):
    """公共课程不能删除，但可以按用户移除，且只影响自己。"""
    settings = get_settings()
    monkeypatch.setattr(settings, 'data_dir', tmp_path)
    monkeypatch.setattr(settings, 'db_path', tmp_path / 'app.db')
    with TestClient(app) as client:
        alice, bob = _auth(client, 'alice'), _auth(client, 'bob')
        own = client.post('/api/courses', json={'name': '语文'}, headers=alice).json()['id']

        ids = lambda headers, query='': [c['id'] for c in client.get('/api/courses' + query, headers=headers).json()]
        assert 'physics' in ids(alice) and not ids(alice, '?hidden=true')

        # 自己的课程只能删除，不能用移除
        assert client.post(f'/api/courses/{own}/hide', headers=alice).status_code == 422

        assert client.post('/api/courses/physics/hide', headers=alice).is_success
        assert 'physics' not in ids(alice) and ids(alice, '?hidden=true') == ['physics']
        assert 'physics' in ids(bob)  # 只影响 alice 自己的列表
        assert client.get('/api/documents', headers={'X-Course-Id': 'physics', **alice}).is_success

        assert client.delete('/api/courses/physics/hide', headers=alice).is_success
        assert 'physics' in ids(alice) and not ids(alice, '?hidden=true')
        assert client.delete('/api/courses/physics/hide', headers=alice).status_code == 404
