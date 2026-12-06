"""입력 화면의 난수 재현 번호와 봇 수. 엔진은 돌리지 않는다."""
import pytest
from streamlit.testing.v1 import AppTest

from pipo.app import run_options as RO
from pipo.sample import sample_bots


def test_seed_text_is_checked():
    assert RO.parse_seed("") == (None, None) and RO.parse_seed("   ") == (None, None) and RO.parse_seed(None) == (None, None)
    assert RO.parse_seed(" 1,234,567 ") == (1234567, None) and RO.parse_seed("2147483647") == (2**31 - 1, None)
    for bad, word in (("abc", "숫자만"), ("12.5", "숫자만"), ("-3", "숫자만"), ("0", "부터"), ("2147483648", "까지")):
        value, error = RO.parse_seed(bad)
        assert value is None and word in error and bad in error


def test_bot_count_is_one_of_the_choices():
    assert RO.BOT_CHOICES == (300, 1000, 3000, 10000) and RO.BOT_DEFAULT == 1000 and min(RO.BOT_CHOICES) == 300
    assert [RO.check_bots(n) for n in RO.BOT_CHOICES] == list(RO.BOT_CHOICES)
    for bad in (299, 100, 0, 500, 1000.0, "1000", True):
        with pytest.raises(ValueError):
            RO.check_bots(bad)


@pytest.mark.parametrize("n_in,n_out,n", [(100, 5000, 1000), (100, 10, 300), (2000, 0, 3000), (5000, 5000, 1000), (0, 900, 300), (240, 100, 300)])
def test_capacity_matches_the_sampler(n_in, n_out, n):
    """미리 세는 수가 실제 추출(sample_bots)과 같다. 알려 주는 최대 수는 모자라지 않게 뽑힌다."""
    sampling = {"age_sigma": 5, "spill_cap": 0.2, "candidate_range_sigma": 3}
    people = [{"persona_uuid": f"in{i:05d}", "age": 30} for i in range(n_in)] + [{"persona_uuid": f"out{i:05d}", "age": 38} for i in range(n_out)]
    chosen, info = sample_bots(people, (25, 34), n, 7, sampling)
    assert RO.selectable(n_in, n_out, 0.2, n) == len(chosen)
    most = RO.max_bots(n_in, n_out, 0.2, n)
    assert (most == n) == (not info["short"])
    if most:
        assert len(sample_bots(people, (25, 34), most, 7, sampling)[0]) == most
    assert RO.selectable(n_in, n_out, 0.2, most + 1) < most + 1 or most == n


APP = """
from types import SimpleNamespace
from pipo.app import analysis_input as A
A._chromium = lambda: (True, '')
A._capacity = lambda db, pool, age: CAP
show = A.show
show('/tmp/not-used.duckdb', lambda db: {'pools': [{'pool_version': 'v', 'topics': ['shopping']}]}, lambda: None, lambda: 777)
"""


def _app(cap=(50000, 50000, 0.2), files=True):
    at = AppTest.from_string(APP.replace("CAP", repr(cap)))
    if files:
        from pipo.app.analysis_input import StoredUpload
        at.session_state["analysis_draft"] = {"files": (StoredUpload("a.html", b"<h1>x</h1>"),), "topic": "shopping", "age": (25, 34), "confirm": True}
        at.session_state["restore_analysis_draft"] = True
    at.run(timeout=30)
    assert not at.exception
    return at


def _go(at):
    return next(b for b in at.button if b.label == "분석 시작")


def test_seed_and_bots_reach_the_job():
    at = _app()
    bar = next(r for r in at.select_slider if r.label == "봇 수")       # 드래그 막대: 멈추는 지점은 네 곳뿐, 기본 1,000
    assert list(bar.options) == ["300명", "1,000명", "3,000명", "10,000명"] and bar.value == 1000
    assert not at.radio and len(at.slider) == 1                       # 그 사이 값을 고를 수 있는 막대는 타깃 연령 하나뿐
    assert not any("pipo-stops" in h.body for h in at.html)          # 지점 설명 줄은 두지 않음: 막대와 값만
    assert next(t for t in at.text_input if t.label.startswith("난수 재현 번호")).value == ""
    _go(at).click().run(timeout=30)
    job = at.session_state["analysis_job"]
    assert (job["seed"], job["n"], job["seed_text"]) == (777, 1000, "")              # 비우면 새 번호
    at = _app()
    next(r for r in at.select_slider if r.label == "봇 수").set_value(3000)
    next(t for t in at.text_input if t.label.startswith("난수 재현 번호")).set_value("123,456")
    at.run(timeout=30)
    assert not _go(at).disabled
    _go(at).click().run(timeout=30)
    job = at.session_state["analysis_job"]
    assert (job["seed"], job["n"], job["seed_text"]) == (123456, 3000, "123456")     # 넣으면 그 번호


def test_bad_seed_and_short_pool_block_the_start():
    at = _app()
    next(t for t in at.text_input if t.label.startswith("난수 재현 번호")).set_value("12ab").run(timeout=30)
    assert any("숫자만" in e.value for e in at.error) and _go(at).disabled
    at = _app(cap=(400, 100000, 0.2))                                               # 타깃 연령 400명: 500명까지
    warning = " ".join(w.value for w in at.warning)
    assert "1,000명을 뽑을 수 없습니다" in warning and "500명까지" in warning and "300명 이하" in warning and _go(at).disabled
    next(r for r in at.select_slider if r.label == "봇 수").set_value(300).run(timeout=30)
    assert not at.warning and not _go(at).disabled
