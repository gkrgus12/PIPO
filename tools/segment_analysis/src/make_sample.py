"""샘플 행 번호를 뽑아 CSV로 저장한다(명세서 5절).

사용:
    python src/make_sample.py --input data/.../ko_KR.parquet --output outputs/sample_indices.csv
"""
from __future__ import annotations

import argparse
from pathlib import Path

import numpy as np
import pandas as pd

from pipeline import count_rows


def draw_indices(start: int, end: int, n: int, seed: int) -> np.ndarray:
    """start~end(양 끝 포함)에서 n개를 겹치지 않게 뽑아 오름차순으로 돌려준다."""
    size = end - start + 1
    if n > size:
        raise ValueError(f"구간의 행 수({size:,})보다 많이 뽑을 수 없다")
    rng = np.random.default_rng(seed)
    return np.sort(rng.choice(size, size=n, replace=False) + start).astype(np.int64)


def read_indices(path: str | Path) -> np.ndarray:
    return pd.read_csv(path)["row_index"].to_numpy(dtype=np.int64)


def main():
    ap = argparse.ArgumentParser(description="샘플 행 번호를 뽑는다.")
    ap.add_argument("--input", required=True, help="원본 parquet 파일 또는 폴더(행 수 확인용)")
    ap.add_argument("--output", required=True, help="행 번호를 저장할 CSV")
    ap.add_argument("--n", type=int, required=True, help="뽑을 건수")
    ap.add_argument("--seed", type=int, required=True, help="난수 시드")
    ap.add_argument("--start", type=int, default=0, help="구간 시작 행 번호(포함)")
    ap.add_argument("--end", type=int, default=None, help="구간 끝 행 번호(포함). 생략하면 마지막 행")
    args = ap.parse_args()
    end = args.end if args.end is not None else count_rows(args.input) - 1
    idx = draw_indices(args.start, end, args.n, args.seed)
    Path(args.output).parent.mkdir(parents=True, exist_ok=True)
    pd.DataFrame({"row_index": idx}).to_csv(args.output, index=False)
    print(f"저장: {args.output} ({len(idx):,}건, 구간 {args.start:,}~{end:,}, 시드 {args.seed})")


if __name__ == "__main__":
    main()
