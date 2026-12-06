"""원본 Parquet를 조각 단위로 읽어 봇 메타데이터 표로 바꾼다.

100만 행을 한꺼번에 메모리에 올리지 않는다. 필요한 컬럼만, 조각(batch) 단위로 읽는다.
모든 규칙은 행 단위로 계산되므로(전체 통계는 thresholds.json에서 읽는다)
어떤 구간을 어떤 크기로 잘라 실행해도 같은 사람의 결과는 같다.
"""
from __future__ import annotations

from pathlib import Path
from typing import Iterator

import numpy as np
import pandas as pd
import pyarrow as pa
import pyarrow.parquet as pq

import interest
import profile_cols
import traits
from config import PROFILE_COLUMNS, SOURCE_COLUMNS, TRAIT_COLUMNS, Config

BATCH_SIZE = 50_000

def output_schema(cfg: Config) -> pa.Schema:
    """내부용 파일의 자료형. 신상 정보는 문자열(age는 int64), 성향 축과 주제 관심도는 int8."""
    return pa.schema(
        [(c, pa.int64() if c == "age" else pa.string()) for c in PROFILE_COLUMNS]
        + [(c, pa.int8()) for c in TRAIT_COLUMNS + cfg.interest_columns]
    )


def find_source_files(path: str | Path) -> list[Path]:
    """파일 하나 또는 폴더. 폴더면 안의 parquet 파일을 파일명 오름차순으로."""
    p = Path(path)
    if p.is_dir():
        files = sorted(p.rglob("*.parquet"))
        if not files:
            raise FileNotFoundError(f"{p} 안에 parquet 파일이 없다")
        return files
    if not p.exists():
        raise FileNotFoundError(p)
    return [p]


def count_rows(path: str | Path) -> int:
    return sum(pq.ParquetFile(f).metadata.num_rows for f in find_source_files(path))


def iter_source(
    path: str | Path,
    columns: list[str] = SOURCE_COLUMNS,
    start: int | None = None,
    end: int | None = None,
    indices: np.ndarray | None = None,
    batch_size: int = BATCH_SIZE,
) -> Iterator[tuple[np.ndarray, pd.DataFrame]]:
    """(행 번호 배열, 데이터프레임)을 차례로 낸다.

    행 번호는 파일을 받은 그대로의 순서로 0번부터 센다(명세서 1절).
    start, end는 양 끝을 포함한다. indices를 주면 그 행 번호만 고른다.
    """
    if indices is not None:
        indices = np.unique(np.asarray(indices, dtype=np.int64))
    offset = 0
    for f in find_source_files(path):
        pf = pq.ParquetFile(f)
        for batch in pf.iter_batches(batch_size=batch_size, columns=columns):
            n = batch.num_rows
            rows = np.arange(offset, offset + n, dtype=np.int64)
            offset += n
            if end is not None and rows[0] > end:
                return
            mask = np.ones(n, dtype=bool)
            if start is not None:
                mask &= rows >= start
            if end is not None:
                mask &= rows <= end
            if indices is not None:
                mask &= np.isin(rows, indices)
            if not mask.any():
                continue
            df = batch.to_pandas()
            if not mask.all():
                df = df[mask].reset_index(drop=True)
            yield rows[mask], df


def process(df: pd.DataFrame, cfg: Config) -> pd.DataFrame:
    """원본 조각 하나를 명세서 2절의 컬럼(신상 정보, 성향 축, 주제 관심도)으로 바꾼다."""
    out = {}
    for col in PROFILE_COLUMNS:
        out[col] = profile_cols.PROFILE_FUNCTIONS[col](df, cfg).to_numpy()
    for col in TRAIT_COLUMNS:
        out[col] = traits.TRAIT_FUNCTIONS[col](df, cfg)
    out.update(interest.grades(df, cfg))
    return pd.DataFrame(out, columns=cfg.output_columns)


def to_table(out: pd.DataFrame, cfg: Config) -> pa.Table:
    return pa.Table.from_pandas(out, schema=output_schema(cfg), preserve_index=False)


def build(
    source: str | Path,
    output: str | Path,
    cfg: Config,
    start: int | None = None,
    end: int | None = None,
    indices: np.ndarray | None = None,
    progress: bool = True,
) -> int:
    """구간(또는 행 번호 목록)을 가공해 Parquet로 저장한다. 저장한 행 수를 돌려준다."""
    cfg.require_thresholds()
    output = Path(output)
    output.parent.mkdir(parents=True, exist_ok=True)
    tmp = output.with_suffix(output.suffix + ".tmp")
    total = 0
    writer = pq.ParquetWriter(tmp, output_schema(cfg))
    try:
        for rows, df in iter_source(source, start=start, end=end, indices=indices):
            writer.write_table(to_table(process(df, cfg), cfg))
            total += len(df)
            if progress:
                print(f"  {rows[-1] + 1:>9,}번 행까지 읽음, {total:>9,}건 저장", flush=True)
    finally:
        writer.close()
    if indices is not None and total != len(np.unique(indices)):
        tmp.unlink(missing_ok=True)
        raise ValueError(f"요청한 행 번호 {len(np.unique(indices)):,}개 중 {total:,}개만 찾았다")
    tmp.replace(output)
    return total
