import json, sys, re
import pandas as pd
df = pd.DataFrame(json.load(open(sys.argv[1], encoding="utf-8")))
P = ["persona","professional_persona"]
ALL = P+["sports_persona","arts_persona","travel_persona","culinary_persona","family_persona","cultural_background","hobbies_and_interests","skills_and_expertise","career_goals_and_ambitions"]
def txt(cols): return df[cols].fillna("").agg(" ".join, axis=1)
tP, tA = txt(P), txt(ALL)
# 후보 요인: (양극 사전 low, high, 볼 필드)
C = {
 "인내심": (r"느긋|여유로운 성격|참을성|인내심이 강|묵묵히|차분", r"성급|조급|급한 성격|성격이 급|참지 못|기다리지 못|서두르", tP),
 "디지털 숙련도": (r"스마트폰.{0,8}(서툴|어려|익숙하지)|기계치|디지털.{0,6}(낯설|서툴)|자녀.{0,10}(도움|물어)", r"엑셀|프로그래밍|코딩|앱으로|온라인으로|디지털 기기|태블릿|노트북|키오스크|유튜브|SNS|인스타그램|검색해", tA),
 "정보 처리 깊이": (r"즉흥|대충|직감|감으로|깊이 따지지", r"꼼꼼|철저|세심|비교|따져|분석|검토|정리", tP),
 "신뢰·위험 민감도": (r"과감|모험|대담|도전적", r"신중|조심|의심|경계심|안전을 중시|보수적|위험을 피", tP),
 "혜택·가격 민감도": (r"아낌없이|씀씀이|사치|명품|고급", r"절약|알뜰|가성비|할인|저렴|아끼|짠돌|쿠폰|적립|포인트|특가|세일", tA),
 "충동성": (r"계획적|계획을 세|미리 준비", r"충동|즉흥적|덥석|홀린 듯|일단 사|지름", tA),
 "변화 수용도": (r"익숙한|고집|옛 방식|전통을 고수|변화를 싫|낯선 것을 꺼", r"새로운 (것|시도|기술|도전)|트렌드|최신 유행|호기심|얼리어답터|도전하는", tA),
 "사회적 영향 수용": (r"남의 시선.{0,6}(신경 쓰지 않|개의치)|자기 주관|소신", r"입소문|추천을 받|후기|리뷰|지인.{0,6}(추천|권유)|유행을 따|남들.{0,4}(하는|따라)", tA),
 "시간 여유": (r"바쁜|눈코 뜰 새|야근|격무|쉴 틈", r"여유로운 (일상|시간|노후)|은퇴 후|한가", tA),
}
rows=[]
for k,(lo,hi,t) in C.items():
    l=t.str.contains(lo); h=t.str.contains(hi)
    rows.append((k, round(l.mean()*100,1), round(h.mean()*100,1), round((l|h).mean()*100,1), round((l&h).mean()*100,1)))
print(pd.DataFrame(rows, columns=["요인","저(%)","고(%)","커버리지(%)","충돌(%)"]).to_string(index=False))
