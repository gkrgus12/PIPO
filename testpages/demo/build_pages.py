"""발표 시연용 합성 페이지 세 판을 만든다 (가상 브랜드 하늬마트, P5 타임세일 바탕).

- v0 못 만든 판: 깨진 상품 이미지, 화면보다 넓은 배너(가로 스크롤), 흐린 유의사항 글, 작고 흐린 구매 버튼,
  입력 항목이 많은 주문서
- v1 1차 수정: v0 리포트의 첫인상·읽기·버튼 문제만 고침 (주문서는 그대로)
- v2 2차 수정: v1 리포트의 주문서 이탈을 보고 필수 입력 항목을 줄임

시연용이며 분석 근거가 아님. 실행: python -I -X utf8 testpages/demo/build_pages.py
"""

from __future__ import annotations

from pathlib import Path

HERE = Path(__file__).resolve().parent

VERSIONS = {
    "v0": dict(broken_img=True, wide_banner=True, notice_fg="#C4C4C4", cta_bg="#F4A7B0", cta_h=22, cta_font=12,
               long_form=True),
    "v1": dict(broken_img=False, wide_banner=False, notice_fg="#555555", cta_bg="#222222", cta_h=48, cta_font=16,
               long_form=True),
    "v2": dict(broken_img=False, wide_banner=False, notice_fg="#555555", cta_bg="#222222", cta_h=48, cta_font=16,
               long_form=False),
}

PRODUCTS = [
    ("겨울 극세사 이불 (퀸)", "55%", "35,900원", "79,800원", "선착순 300개 · 남은 수량 47개", "#FDE2E4"),
    ("스테인리스 보온 텀블러 500ml", "40%", "11,940원", "19,900원", "선착순 500개 · 남은 수량 212개", "#E2ECFD"),
    ("국산 햇 고구마 3kg", "30%", "13,930원", "19,900원", "", "#E5F6E8"),
]

NOTICE = [
    "타임세일은 오늘 23시 59분에 끝나며, 끝난 뒤에는 세일 가격으로 살 수 없습니다.",
    "선착순 수량이 모두 팔리면 남은 시간과 상관없이 세일 가격이 끝납니다.",
    "1인당 상품별 2개까지 살 수 있고, 같은 상품을 여러 번 나눠 주문하면 주문이 취소될 수 있습니다.",
    "세일 상품은 쿠폰·적립금과 함께 쓸 수 없으며, 결제 수단 할인은 결제 화면에서 따로 안내합니다.",
    "단순 변심 반품은 받은 날부터 7일 안에 신청할 수 있고, 왕복 배송비 6,000원은 주문한 분이 냅니다.",
    "제주·도서산간 지역은 추가 배송비가 붙고 배송이 2~3일 늦어질 수 있습니다.",
]


def landing(o: dict) -> str:
    banner = ('<div class="banner" id="banner_wide">오늘만! 전 품목 최대 55% 할인 · 무료배송 · 카드 즉시할인</div>'
              if o["wide_banner"] else "")
    cards = []
    for i, (name, rate, price, orig, qty, color) in enumerate(PRODUCTS, start=1):
        img = (f'<img class="img" id="img_{i}" src="product_{i}.jpg" alt="{name}">' if (o["broken_img"] and i == 1)
               else f'<div class="img" style="background:{color}"></div>')
        qty_html = f'<p class="qty">{qty}</p>' if qty else ""
        cards.append(f'''<div class="card" id="product_{i}">
  {img}
  <p class="name">{name}</p>
  <p class="price"><b>{rate}</b>{price}<s>{orig}</s></p>
  {qty_html}
  <a id="cta_buy_{i}" href="../1_step/index.html?item={i}">바로 구매</a>
</div>''')
    notice = "\n".join(f"    <li>{t}</li>" for t in NOTICE)
    return f'''<!doctype html>
<html lang="ko">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>하늬마트 오늘만 타임세일</title>
<style>
*{{box-sizing:border-box;margin:0;padding:0}}
body{{font-family:"Malgun Gothic","Apple SD Gothic Neo",sans-serif;color:#222222;background:#FFFFFF;line-height:1.5}}
.header{{height:52px;display:flex;align-items:center;padding:0 16px;font-size:18px;font-weight:800;color:#D7263D}}
.banner{{width:440px;padding:8px 16px;background:#FFE14D;color:#222222;font-size:14px;font-weight:700;white-space:nowrap}}
.hero{{padding:24px 16px;background:#D7263D;color:#FFFFFF}}
.hero .tag{{font-size:14px;font-weight:700}}
.hero h1{{font-size:30px;line-height:1.3;margin-top:6px}}
.hero .time{{margin-top:14px;display:inline-block;padding:6px 14px;border-radius:16px;background:#FFFFFF;color:#D7263D;font-size:15px;font-weight:800}}
.card{{margin:16px 16px 0;padding:14px;border:1px solid #EEEEEE;border-radius:14px}}
.card .img{{display:block;width:100%;height:150px;border-radius:10px}}
.card .name{{font-size:16px;margin-top:10px}}
.card .price{{margin-top:4px;font-size:15px}}
.card .price b{{color:#D7263D;font-size:20px;margin-right:6px}}
.card .price s{{color:#999999;margin-left:6px}}
.card .qty{{margin-top:4px;font-size:13px;color:#D7263D;font-weight:700}}
.card a{{display:block;margin-top:10px;height:{o["cta_h"]}px;line-height:{o["cta_h"]}px;border-radius:8px;background:{o["cta_bg"]};color:#FFFFFF;text-align:center;font-size:{o["cta_font"]}px;font-weight:700;text-decoration:none}}
.notice{{margin-top:32px;padding:24px 16px;background:#F5F5F5}}
.notice h3{{font-size:16px;color:{o["notice_fg"]}}}
.notice li{{font-size:13px;color:{o["notice_fg"]};margin:6px 0 0 16px}}
.foot{{padding:20px;font-size:12px;color:#888888;text-align:center}}
</style>
</head>
<body>
<div class="header" id="header">하늬마트</div>
{banner}
<section class="hero" id="hero">
  <p class="tag">오늘 하루만 · 전 품목</p>
  <h1>타임세일<br>최대 55% 할인</h1>
  <span class="time">오늘 23:59 종료</span>
</section>

{chr(10).join(cards)}

<section class="notice" id="notice_block">
  <h3>유의사항</h3>
  <ul>
{notice}
  </ul>
</section>
<p class="foot" id="footer_note">BIBO 발표 시연용 합성 페이지 · 하늬마트는 가상 브랜드입니다</p>
</body>
</html>
'''


FIELDS_LONG = [
    ("o_name", "받는 분", "text", "receiver", True, ""),
    ("o_phone", "연락처", "tel", "phone", True, ""),
    ("o_birth", "생년월일", "text", "birth", True, "예: 19990101"),
    ("o_email", "이메일 (주문 안내용)", "email", "email", True, ""),
    ("o_zip", "배송지", "text", "zipcode", True, "우편번호"),
    ("o_addr", None, "text", "address", True, "상세 주소"),
    ("o_memo", "배송 메모", "text", "memo", True, "예: 문 앞에 놓아 주세요"),
]
FIELDS_SHORT = [
    ("o_name", "받는 분", "text", "receiver", True, ""),
    ("o_phone", "연락처", "tel", "phone", True, ""),
    ("o_zip", "배송지", "text", "zipcode", True, "우편번호"),
    ("o_addr", None, "text", "address", True, "상세 주소"),
    ("o_memo", "배송 메모", "text", "memo", False, "선택"),
]


def step(o: dict) -> str:
    rows = []
    for fid, label, typ, name, req, ph in (FIELDS_LONG if o["long_form"] else FIELDS_SHORT):
        r = " required" if req else ""
        star = ' <span class="req">*</span>' if req else ""
        if label:
            rows.append(f'  <label for="{fid}">{label}{star}</label>')
        rows.append(f'  <input type="{typ}" id="{fid}" name="{name}" placeholder="{ph}"{r}>')
    rows.append('  <label for="o_pay">결제 수단 <span class="req">*</span></label>')
    rows.append('  <select id="o_pay" name="pay_method" required><option>선택</option><option>신용·체크카드</option>'
                '<option>계좌이체</option><option>휴대폰 결제</option></select>')
    if o["long_form"]:
        rows.append('  <label class="agree"><input type="checkbox" id="o_agree_mkt" name="agree_marketing" required> '
                    '마케팅 정보 수신 동의 <span class="req">*</span></label>')
    form = "\n".join(rows)
    return f'''<!doctype html>
<html lang="ko">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>하늬마트 주문서</title>
<style>
*{{box-sizing:border-box;margin:0;padding:0}}
body{{font-family:"Malgun Gothic","Apple SD Gothic Neo",sans-serif;color:#222222;background:#FFFFFF;line-height:1.5}}
.top{{height:52px;display:flex;align-items:center;padding:0 16px;font-size:16px;font-weight:700;border-bottom:1px solid #EEEEEE}}
.title{{padding:20px 16px 0}}
.title h1{{font-size:22px}}
.item{{margin:14px 16px 0;padding:14px;border-radius:10px;background:#F5F5F5;font-size:14px}}
form{{padding:4px 16px 0}}
label{{display:block;font-size:14px;font-weight:700;margin-top:16px}}
label .req{{color:#D7263D}}
label.agree{{display:flex;gap:8px;align-items:center;font-weight:400}}
label.agree input{{width:20px;height:20px;margin:0}}
input,select{{display:block;width:100%;height:48px;margin-top:6px;border:1px solid #DDDDDD;border-radius:8px;padding:0 12px;font-size:16px;font-family:inherit;background:#FFFFFF}}
.pay{{display:block;margin:24px 16px 0;width:343px;height:54px;border:0;border-radius:10px;background:#D7263D;color:#FFFFFF;font-size:17px;font-weight:700;font-family:inherit}}
.done{{margin:10px 16px 0;font-size:14px;color:#D7263D;min-height:21px}}
.foot{{padding:28px 16px;font-size:12px;color:#888888;text-align:center}}
</style>
</head>
<body>
<div class="top">주문서</div>
<div class="title"><h1>배송 정보와 결제 수단</h1></div>
<div class="item" id="order_item">타임세일 상품 1개 · 주문 금액은 상품을 고른 화면의 세일 가격</div>
<form id="order_form" onsubmit="return false">
{form}
</form>
<button type="button" class="pay" id="btn_pay" onclick="document.getElementById('done').textContent='결제 화면은 이 시연 페이지에 없어요.'">결제하기</button>
<p class="done" id="done"></p>
<p class="foot">BIBO 발표 시연용 합성 페이지 · 가상 브랜드</p>
</body>
</html>
'''


def main() -> None:
    for v, o in VERSIONS.items():
        for sub, html in (("0_landing", landing(o)), ("1_step", step(o))):
            d = HERE / f"timesale_{v}" / sub
            d.mkdir(parents=True, exist_ok=True)
            (d / "index.html").write_text(html, encoding="utf-8")
    print("ok", list(VERSIONS))


if __name__ == "__main__":
    main()
