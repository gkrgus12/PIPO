from pipo.app.element_picker import ordered_rows


def test_count_rate_and_original_page_orders_use_different_denominators():
    rows=[{'id':'a','name':'첫 화면','position':'페이지 상단','ended':50,'seen':100,'local_rate':.5},
          {'id':'b','name':'약관','position':'페이지 하단','ended':9,'seen':10,'local_rate':.9},
          {'id':'c','name':'배너','position':'페이지 상단','ended':0,'seen':0,'local_rate':None}]
    assert [r['id'] for r in ordered_rows(rows,'','종료 인원순')]==['a','b','c']
    assert [r['id'] for r in ordered_rows(rows,'','이탈률순')]==['b','a','c']
    assert [r['id'] for r in ordered_rows(rows,'','페이지순')]==['a','b','c']
    assert [r['id'] for r in ordered_rows(rows,'상단','종료 인원순')]==['a','c']
    assert ordered_rows(rows,'존재하지 않는 요소','페이지순')==[]
