from app.ingest.parser import ParsedPage, _split_paragraphs
from app.qa import ask
from app.evaluation.metrics import citation_resolvable
from app.seed import ensure_seeded


def test_paragraph_ids():
    rows = _split_paragraphs([ParsedPage(page_no=1, text='# 标题\n不断加速。\n速度变大。')])
    assert [p.order_no for p in rows] == [1, 2, 3]


def test_evidence():
    ensure_seeded()
    result = ask('牛顿第二定律是什么？', user_id='eval')
    assert result['prerequisites']
    cite = result['citations'][0]
    assert '牛顿第二定律' in cite['text'] and citation_resolvable(cite)
    assert not citation_resolvable(dict(cite, char_end=999999))
    assert not ask('明天北京下雨吗？', user_id='eval')['citations']
