"""원본 데이터를 봇 메타데이터 표(Parquet)로 가공한다.

사용:
    # 전체
    python src/build_bots.py --input data/.../ko_KR.parquet --start 0 --end 999999 --output outputs/bots_all.parquet
    # 샘플(행 번호 목록)
    python src/build_bots.py --input data/.../ko_KR.parquet --indices outputs/sample_indices.csv --output outputs/bots_sample_10k.parquet
"""
from __future__ import annotations

import argparse

from config import load_config
from make_sample import read_indices
from pipeline import build


def main():
    ap = argparse.ArgumentParser(description="봇 메타데이터 표를 만든다.")
    ap.add_argument("--input", required=True, help="원본 parquet 파일 또는 폴더")
    ap.add_argument("--output", required=True, help="결과 parquet 경로")
    ap.add_argument("--start", type=int, default=None, help="구간 시작 행 번호(포함)")
    ap.add_argument("--end", type=int, default=None, help="구간 끝 행 번호(포함)")
    ap.add_argument("--indices", default=None, help="행 번호 목록 CSV(row_index 컬럼). 주면 그 행만 가공한다")
    args = ap.parse_args()
    if args.indices is None and (args.start is None or args.end is None):
        ap.error("--start와 --end를 함께 주거나 --indices를 준다")
    cfg = load_config()
    indices = read_indices(args.indices) if args.indices else None
    n = build(args.input, args.output, cfg, start=args.start, end=args.end, indices=indices)
    print(f"저장: {args.output} ({n:,}건)")


if __name__ == "__main__":
    main()
