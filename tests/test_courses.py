from fastapi.testclient import TestClient
from app.config import get_settings
from app.main import app


def test_course_isolation(tmp_path, monkeypatch):
    settings = get_settings()
    monkeypatch.setattr(settings, 'data_dir', tmp_path)
    monkeypatch.setattr(settings, 'db_path', tmp_path / 'app.db')
    with TestClient(app) as client:
        assert client.get('/api/courses').json()[0]['id'] == 'physics'
        for name, term, detail in [('生物', '光合作用', '合成有机物'), ('数学', '导数', '瞬时变化率')]:
            created = client.post('/api/courses', json={'name': name})
            assert created.status_code == 201
            headers = {'X-Course-Id': created.json()['id']}
            assert client.get('/api/stats', headers=headers).json()['counts']['documents'] == 0
            assert client.post('/api/seed', headers=headers).status_code == 403
            text = {'生物': '光合作用是绿色植物利用光能合成有机物并释放氧气的过程。', '数学': '导数是函数在某一点的瞬时变化率，表示曲线在该点的切线斜率。'}[name]
            upload = client.post('/api/documents/upload', headers=headers, files={'file': ('lesson.txt', text.encode())})
            assert upload.is_success, upload.text
            result = client.post('/api/qa/ask', headers=headers, json={'question': f'什么是{term}？'}).json()
            assert detail in result['answer'] and result['citations'], result
            assert not client.post('/api/qa/ask', headers=headers, json={'question': '牛顿第二定律是什么？'}).json()['citations']
        assert client.get('/api/stats', headers={'X-Course-Id': 'missing'}).status_code == 404
