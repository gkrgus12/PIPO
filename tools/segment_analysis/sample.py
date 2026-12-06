import requests, json, sys, time
out = sys.argv[1]
rows = []
# 25 offsets evenly over 0..499,900, 100 rows each -> 2,500 rows
for i in range(25):
    off = i * 20000 + 137
    for t in range(3):
        r = requests.get("https://datasets-server.huggingface.co/rows",
            params={"dataset":"nvidia/Nemotron-Personas-Korea","config":"default","split":"train","offset":off,"length":100}, timeout=60)
        if r.ok: break
        time.sleep(2)
    rows += [x["row"] | {"row_idx": x["row_idx"]} for x in r.json()["rows"]]
json.dump(rows, open(out, "w", encoding="utf-8"), ensure_ascii=False)
print(len(rows))
