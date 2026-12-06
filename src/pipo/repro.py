"""계산 코드의 재현 가능성 식별. 화면 코드와 경로는 지문에서 제외."""
import hashlib
from pathlib import Path


def runtime_signature():
    root=Path(__file__).parent
    files=sorted((root/'engine').glob('*.py'))+[root/name for name in ('page.py','rng.py','personas.py','sample.py','harness.py','harness_words.py','contracts.py')]
    digest=hashlib.sha256()
    for p in files:
        digest.update(p.name.encode());digest.update(p.read_bytes().replace(b'\r\n',b'\n'))
    return digest.hexdigest()
