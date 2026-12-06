"""내부용 파일(bots_all.parquet)을 엔진 전달 형식(bibo_botpool_<버전>.parquet)으로 바꾼다.

엔진 형식은 팀 확정 전이라 바뀔 수 있다. 그래서 가공 코드와 내부용 파일은 그대로 두고
이 변환 단계만 따로 둔다. 열 이름 대응은 mappings/botpool_columns.json에서 읽는다.

사용:
    python src/export_botpool.py --input outputs/bots_all.parquet --output outputs/bibo_botpool_v0.6.parquet
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path

import pandas as pd
import pyarrow as pa
import pyarrow.parquet as pq

from config import MAPPINGS

BATCH_SIZE = 200_000


class BotpoolFormatError(ValueError):
    """내부용 파일이 엔진 형식으로 바꿀 수 없는 값을 갖고 있을 때."""


def load_columns(path: Path = MAPPINGS / "botpool_columns.json") -> dict:
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def output_columns(spec: dict) -> list[str]:
    """엔진 형식의 열 이름을 순서대로."""
    suffix = spec["status_suffix"]
    interest = spec["interest"]
    cols = [spec["uuid"]["target"]]
    cols += [c["target"] for c in spec["profile"]]
    cols += [c["target"] for c in spec["traits"]]
    cols += [c["target"] + suffix for c in spec["traits"]]
    cols += [interest["column_prefix"] + t["name"] for t in interest["topics"]]
    cols += [interest["status_column"]]
    return cols


def source_columns(spec: dict) -> list[str]:
    interest = spec["interest"]
    return ([spec["uuid"]["source"]] + [c["source"] for c in spec["profile"]]
            + [c["source"] for c in spec["traits"]] + [t["source"] for t in interest["topics"]])


def convert(df: pd.DataFrame, spec: dict) -> pd.DataFrame:
    """내부용 표 한 조각을 엔진 형식으로 바꾼다. 값이 형식에 맞지 않으면 오류."""
    missing = [c for c in source_columns(spec) if c not in df.columns]
    if missing:
        raise BotpoolFormatError(f"내부용 파일에 열이 없다: {missing}")
    status = spec["status_values"]
    suffix = spec["status_suffix"]
    interest = spec["interest"]
    lo, hi = spec["trait_range"]["min"], spec["trait_range"]["max"]
    out = {}

    u = spec["uuid"]
    uuid = df[u["source"]].astype("string")
    bad = ~uuid.str.fullmatch(u["pattern"]).fillna(False)
    if bad.any():
        raise BotpoolFormatError(
            f"{u['source']} 값 {int(bad.sum()):,}건이 형식({u['pattern']})에 맞지 않는다. 예: {uuid[bad].head(5).tolist()}"
        )
    out[u["target"]] = uuid.astype(object)

    for c in spec["profile"]:
        out[c["target"]] = df[c["source"]]

    def graded(source: str, target: str) -> pd.Series:
        v = df[source]
        wrong = v.notna() & ~v.between(lo, hi)
        if wrong.any():
            raise BotpoolFormatError(f"{source} 값 {int(wrong.sum()):,}건이 {lo}~{hi} 범위 밖이다")
        return v.astype("Int8")

    for c in spec["traits"]:
        out[c["target"]] = graded(c["source"], c["target"])
    for c in spec["traits"]:
        # 값이 비어 있으면 점수가 없는 것이다
        out[c["target"] + suffix] = out[c["target"]].isna().map({False: status["scored"], True: status["unscored"]})

    topics = interest["topics"]
    for t in topics:
        out[interest["column_prefix"] + t["name"]] = graded(t["source"], t["name"])
    if topics:
        any_missing = pd.concat([out[interest["column_prefix"] + t["name"]].isna() for t in topics], axis=1).any(axis=1)
        out[interest["status_column"]] = any_missing.map({False: status["scored"], True: status["unscored"]})
    else:
        out[interest["status_column"]] = pd.Series(status["unscored"], index=df.index)

    return pd.DataFrame(out, columns=output_columns(spec))


def output_schema(spec: dict, source_schema: pa.Schema) -> pa.Schema:
    """엔진 형식의 자료형. 신상 열은 내부용 파일의 자료형을 따르고, 등급은 int8, 나머지는 문자열."""
    suffix = spec["status_suffix"]
    interest = spec["interest"]
    fields = [(spec["uuid"]["target"], pa.string())]
    fields += [(c["target"], source_schema.field(c["source"]).type) for c in spec["profile"]]
    fields += [(c["target"], pa.int8()) for c in spec["traits"]]
    fields += [(c["target"] + suffix, pa.string()) for c in spec["traits"]]
    fields += [(interest["column_prefix"] + t["name"], pa.int8()) for t in interest["topics"]]
    fields += [(interest["status_column"], pa.string())]
    return pa.schema(fields)


def export(source: str | Path, output: str | Path, spec: dict | None = None) -> int:
    """파일 전체를 조각 단위로 바꿔 저장한다. 저장한 행 수를 돌려준다."""
    spec = spec or load_columns()
    output = Path(output)
    output.parent.mkdir(parents=True, exist_ok=True)
    tmp = output.with_suffix(output.suffix + ".tmp")
    pf = pq.ParquetFile(source)
    missing = [c for c in source_columns(spec) if c not in pf.schema_arrow.names]
    if missing:
        raise BotpoolFormatError(f"내부용 파일에 열이 없다: {missing}")
    schema = output_schema(spec, pf.schema_arrow)
    writer = pq.ParquetWriter(tmp, schema)
    total = 0
    seen = set()
    try:
        for batch in pf.iter_batches(batch_size=BATCH_SIZE):
            out = convert(batch.to_pandas(), spec)
            ids = out[spec["uuid"]["target"]]
            dup = ids.duplicated().any() or not seen.isdisjoint(ids)
            if dup:
                raise BotpoolFormatError(f"{spec['uuid']['target']}에 중복이 있다")
            seen.update(ids)
            writer.write_table(pa.Table.from_pandas(out, schema=schema, preserve_index=False))
            total += len(out)
    finally:
        writer.close()
    if total != pf.metadata.num_rows:
        tmp.unlink(missing_ok=True)
        raise BotpoolFormatError(f"행 수가 다르다: 내부용 {pf.metadata.num_rows:,}, 변환 결과 {total:,}")
    tmp.replace(output)
    return total


def main():
    ap = argparse.ArgumentParser(description="내부용 파일을 엔진 전달 형식으로 바꾼다.")
    ap.add_argument("--input", required=True, help="내부용 parquet (예: outputs/bots_all.parquet)")
    ap.add_argument("--output", required=True, help="엔진 전달용 parquet (예: outputs/bibo_botpool_v0.6.parquet)")
    ap.add_argument("--columns", default=str(MAPPINGS / "botpool_columns.json"), help="열 대응 파일")
    args = ap.parse_args()
    n = export(args.input, args.output, load_columns(Path(args.columns)))
    print(f"저장: {args.output} ({n:,}건)")


if __name__ == "__main__":
    main()
