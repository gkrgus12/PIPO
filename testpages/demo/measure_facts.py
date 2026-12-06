"""시연 페이지 정답지 만들기: Edge 헤드리스(CDP)로 375x812에서 재고, 손으로 적은 의미 사실과 합친다.

**하네스가 아님.** 측정은 정해진 id 노드만 봄(시연 페이지 전용). 실제 페이지는 하네스(페이지 구조화 팀원)가 뽑는다.
- 잰 값: bbox, contrast(글자색 vs 처음 만나는 불투명 배경, WCAG 2.x), font_px, font_weight, text_chars,
  page_height_px, quality(깨진 이미지, 가로 스크롤, 잘린 글, 글 겹침, 늘린 이미지, 채우지 않은 글)
- 손으로 적은 값: kind, benefit, urgency, destination, 입력 항목의 sensitive (규칙은 fixtures/synthetic 정답지와 같음:
  전화번호·주소·신분증·금융·생체만 민감)
- 화면 캡처도 같이 저장 (발표용): testpages/demo/shots/<판>_<장>.png

실행: python -I -X utf8 testpages/demo/measure_facts.py   (결과: fixtures/demo/timesale_<판>.json)
"""

from __future__ import annotations

import asyncio
import base64
import json
import shutil
import subprocess
import tempfile
import time
from pathlib import Path

import requests
import websockets

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent.parent
OUT = ROOT / "fixtures" / "demo"
SHOTS = HERE / "shots"
EDGE = r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe"
PORT = 9334
W, H = 375, 812
SENSITIVE = {"phone", "zipcode", "address"}

MEASURE_JS = r"""
(() => {
  const lum = c => { const m = c.match(/[\d.]+/g).map(Number); const ch = m.slice(0,3).map(v => { v/=255; return v<=0.04045 ? v/12.92 : Math.pow((v+0.055)/1.055, 2.4)});
                     return 0.2126*ch[0]+0.7152*ch[1]+0.0722*ch[2]; };
  const alpha = c => { const m = c.match(/[\d.]+/g); return m.length > 3 ? Number(m[3]) : 1; };
  const bgOf = el => { for (let e = el; e; e = e.parentElement) { const b = getComputedStyle(e).backgroundColor; if (alpha(b) >= 1) return b; } return 'rgb(255, 255, 255)'; };
  const contrast = el => { const a = lum(getComputedStyle(el).color), b = lum(bgOf(el)); const hi = Math.max(a,b), lo = Math.min(a,b); return Math.round(((hi+0.05)/(lo+0.05))*100)/100; };
  const mainText = el => { let best = el, n = -1; for (const d of [el, ...el.querySelectorAll('*')]) { const own = [...d.childNodes].filter(x => x.nodeType === 3).map(x => x.textContent.trim()).join('').length; if (own > n) { n = own; best = d; } } return best; };
  const box = el => { const r = el.getBoundingClientRect(); return [Math.round(r.left), Math.round(r.top + scrollY), Math.round(r.width), Math.round(r.height)]; };
  const out = {};
  for (const el of document.querySelectorAll('[id]')) {
    const t = mainText(el); const cs = getComputedStyle(t);
    out[el.id] = { bbox: box(el), contrast: contrast(t), font_px: parseFloat(cs.fontSize), font_weight: Number(cs.fontWeight),
                   text_chars: el.innerText.replace(/\s+/g, ' ').trim().length,
                   fields: el.tagName === 'FORM' ? [...el.querySelectorAll('input,select')].filter(i => !['hidden','button'].includes(i.type)).map(i => ({name: i.name, type: i.type === 'tel' ? 'phone' : (i.tagName === 'SELECT' ? 'select' : i.type), required: i.required})) : null };
  }
  const imgs = [...document.images];
  const leaf = [...document.querySelectorAll('body *')].filter(e => e.children.length === 0 && e.innerText && e.innerText.trim() && getComputedStyle(e).display !== 'none');
  let overlap = 0;
  for (let i = 0; i < leaf.length; i++) for (let j = i+1; j < leaf.length; j++) {
    if (leaf[i].contains(leaf[j]) || leaf[j].contains(leaf[i])) continue;
    const a = leaf[i].getBoundingClientRect(), b = leaf[j].getBoundingClientRect();
    if (a.left < b.right - 1 && b.left < a.right - 1 && a.top < b.bottom - 1 && b.top < a.bottom - 1) overlap++;
  }
  const clipped = [...document.querySelectorAll('body *')].filter(e => { const cs = getComputedStyle(e); return (cs.overflow === 'hidden' || cs.overflowX === 'hidden') && e.innerText && e.scrollWidth > e.clientWidth + 1; }).length;
  const quality = { checked: true,
    broken_images: imgs.filter(i => i.complete && i.naturalWidth === 0).length,
    upscaled_images: imgs.filter(i => i.naturalWidth > 0 && i.getBoundingClientRect().width > i.naturalWidth * 1.5).length,
    h_overflow: document.documentElement.scrollWidth > VIEW_W,
    text_clipped: clipped, overlap_pairs: overlap,
    placeholder_text: (document.body.innerText.match(/lorem ipsum/gi) || []).length };
  return JSON.stringify({ nodes: out, quality, page_height_px: document.documentElement.scrollHeight });
})()
"""

BENEFITS = {
    "hero": {"type": "max", "amount_krw": None, "rate_pct": 55, "cap_krw": None, "text": "타임세일 최대 55% 할인"},
    "product_1": {"type": "rate", "amount_krw": None, "rate_pct": 55, "cap_krw": None, "text": "55% 35,900원 (79,800원)"},
    "product_2": {"type": "rate", "amount_krw": None, "rate_pct": 40, "cap_krw": None, "text": "40% 11,940원 (19,900원)"},
    "product_3": {"type": "rate", "amount_krw": None, "rate_pct": 30, "cap_krw": None, "text": "30% 13,930원 (19,900원)"},
}
URGENCY = {"hero": "deadline", "product_1": "limited_qty", "product_2": "limited_qty", "notice_block": "deadline"}


def landing_elements(m: dict) -> list[dict]:
    n = m["nodes"]
    order = ["hero", "product_1", "cta_buy_1", "product_2", "cta_buy_2", "product_3", "cta_buy_3",
             "notice_block", "footer_note"]
    out = []
    for i, eid in enumerate(order):
        x = n[eid]
        kind = ("cta" if eid.startswith("cta_") else "benefit" if eid.startswith("product_") else
                "notice" if eid == "notice_block" else "text" if eid == "footer_note" else "hero")
        e = {"element_id": eid, "order_idx": i, "phase": "landing", "kind": kind, "bbox": x["bbox"],
             "sticky": False, "interactive": kind == "cta", "text_chars": x["text_chars"],
             "urgency": URGENCY.get(eid, "none"), "source": "dom"}
        if kind in ("cta", "notice", "text"):
            e.update(contrast=x["contrast"], font_px=x["font_px"], font_weight=x["font_weight"])
        if kind == "cta":
            e.update(label="바로 구매", destination="funnel_step_1")
        if eid in BENEFITS:
            e["benefit"] = BENEFITS[eid]
        out.append(e)
    return out


def step_elements(m: dict, start: int) -> list[dict]:
    n = m["nodes"]
    form = n["order_form"]
    fields = [{"name": f["name"], "type": f["type"], "required": f["required"], "sensitive": f["name"] in SENSITIVE}
              for f in form["fields"]]
    return [
        {"element_id": "s1_order_item", "order_idx": start, "phase": "funnel", "kind": "info",
         "bbox": n["order_item"]["bbox"], "sticky": False, "interactive": False, "step_no": 1,
         "text_chars": n["order_item"]["text_chars"], "urgency": "none", "source": "dom"},
        {"element_id": "s1_order_form", "order_idx": start + 1, "phase": "funnel", "kind": "form",
         "bbox": form["bbox"], "sticky": False, "interactive": True, "step_no": 1, "fields": fields,
         "urgency": "none", "source": "dom"},
        {"element_id": "s1_btn_pay", "order_idx": start + 2, "phase": "funnel", "kind": "button",
         "bbox": n["btn_pay"]["bbox"], "sticky": False, "interactive": True, "step_no": 1, "label": "결제하기",
         "contrast": n["btn_pay"]["contrast"], "font_px": n["btn_pay"]["font_px"], "destination": "unknown",
         "urgency": "none", "source": "dom"},
    ]


async def measure(urls: list[tuple[str, str]]) -> dict:
    tabs = None
    for _ in range(50):
        try:
            tabs = requests.get(f"http://127.0.0.1:{PORT}/json", timeout=1).json()
            break
        except Exception:
            time.sleep(0.3)
    ws_url = next(t["webSocketDebuggerUrl"] for t in tabs if t["type"] == "page")
    res = {}
    async with websockets.connect(ws_url, max_size=200_000_000) as ws:
        n = 0

        async def cmd(method, **params):
            nonlocal n
            n += 1
            my = n
            await ws.send(json.dumps({"id": my, "method": method, "params": params}))
            while True:
                msg = json.loads(await ws.recv())
                if msg.get("id") == my:
                    return msg.get("result", msg)

        await cmd("Page.enable")
        await cmd("Emulation.setDeviceMetricsOverride", width=W, height=H, deviceScaleFactor=2, mobile=True)
        for key, url in urls:
            await cmd("Page.navigate", url=url)
            await asyncio.sleep(1.2)
            r = await cmd("Runtime.evaluate", expression=MEASURE_JS.replace("VIEW_W", str(W)), returnByValue=True)
            m = json.loads(r["result"]["value"])
            res[key] = m
            shot = await cmd("Page.captureScreenshot", format="png", captureBeyondViewport=True,
                             clip={"x": 0, "y": 0, "width": W, "height": m["page_height_px"], "scale": 1})
            SHOTS.mkdir(exist_ok=True)
            (SHOTS / f"{key}.png").write_bytes(base64.b64decode(shot["data"]))
    return res


def main() -> None:
    urls = []
    for v in ("v0", "v1", "v2"):
        for sub in ("0_landing", "1_step"):
            urls.append((f"{v}_{sub}", (HERE / f"timesale_{v}" / sub / "index.html").as_uri()))
    prof = Path(tempfile.mkdtemp(prefix="pipo_edge_"))   # 브라우저 프로필은 저장소 밖 임시 폴더
    proc = subprocess.Popen([EDGE, "--headless=new", "--disable-gpu", "--hide-scrollbars",
                             f"--remote-debugging-port={PORT}", f"--user-data-dir={prof}", "about:blank"])
    try:
        res = asyncio.run(measure(urls))
    finally:
        proc.terminate()
        proc.wait(timeout=10)
        shutil.rmtree(prof, ignore_errors=True)
    OUT.mkdir(parents=True, exist_ok=True)
    for v in ("v0", "v1", "v2"):
        lm, sm = res[f"{v}_0_landing"], res[f"{v}_1_step"]
        land = landing_elements(lm)
        q = dict(lm["quality"])
        sq = sm["quality"]
        for k in ("broken_images", "upscaled_images", "text_clipped", "overlap_pairs", "placeholder_text"):
            q[k] = q[k] + sq[k]
        q["h_overflow"] = bool(lm["quality"]["h_overflow"] or sq["h_overflow"])
        doc = {
            "_notes": ["BIBO 발표 시연용 합성 페이지(가상 브랜드 하늬마트) 정답지. 분석 근거가 아님.",
                       "measure_facts.py가 Edge 헤드리스 375x812(DPR 2, 모바일)에서 잰 값 + 손으로 적은 의미 사실(kind, "
                       "benefit, urgency, destination, sensitive). 하네스 출력이 아님.",
                       "quality = landing과 주문서 두 장을 합친 결함 수 (디자인_판단기준.md 2장 C)."],
            "schema_version": "v1", "page_id": f"demo_timesale_{v}", "harness_version": "manual-demo-v1",
            "viewport": {"w": W, "h": H, "device": "mobile"}, "page_height_px": lm["page_height_px"],
            "quality": q, "warnings": [],
            "sources": [{"index": 0, "kind": "folder", "ref": f"testpages/demo/timesale_{v}/0_landing", "sha256": None},
                        {"index": 1, "kind": "folder", "ref": f"testpages/demo/timesale_{v}/1_step", "sha256": None}],
            "elements": land + step_elements(sm, len(land)),
        }
        (OUT / f"timesale_{v}.json").write_text(json.dumps(doc, ensure_ascii=False, indent=1), encoding="utf-8")
        print(v, "height", lm["page_height_px"], "quality", q)


if __name__ == "__main__":
    main()
