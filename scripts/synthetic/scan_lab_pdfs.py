# /// script
# requires-python = ">=3.12"
# dependencies = ["pypdfium2==5.16.1", "pillow==13.0.0", "reportlab==5.2.0"]
# ///
"""Gera as versões ESCANEADAS dos laudos sintéticos: PDFs só de imagem, para testar o OCR (Fase 3).

Lê `tests/fixtures/pdfs/*.pdf` e grava em `tests/fixtures/pdfs-scanned/` (fora do git, decisão D10 do plano da
Fase 3). Cada página vira uma imagem em tons de cinza a 150 dpi, levemente inclinada, com pontos de sujeira, um
pouco de desfoque e compressão JPEG, como um laudo passado no scanner ou fotografado. O PDF resultante não tem
camada de texto.

O gabarito é o mesmo do laudo de origem, com `"scanned": true`.

Uso:
    uv run scripts/synthetic/scan_lab_pdfs.py            # gera (make fixtures-scanned)
    uv run scripts/synthetic/scan_lab_pdfs.py --check    # gera duas vezes e falha se mudar um byte

A geração é determinística (semente por arquivo, PDF invariante e versões fixas), então o CI pode guardar em cache.
"""

from __future__ import annotations

import argparse
import hashlib
import io
import json
import random
import shutil
import sys
import tempfile
from pathlib import Path

import pypdfium2 as pdfium
from PIL import Image, ImageChops, ImageFilter
from reportlab.lib.pagesizes import A4
from reportlab.lib.utils import ImageReader
from reportlab.pdfgen.canvas import Canvas

ROOT = Path(__file__).resolve().parents[2]
SRC = ROOT / "tests" / "fixtures" / "pdfs"
OUT = ROOT / "tests" / "fixtures" / "pdfs-scanned"
DPI = 150


def _seed(name: str) -> int:
    return int.from_bytes(hashlib.sha256(name.encode()).digest()[:8], "big")


def scan_page(image: Image.Image, rng: random.Random) -> Image.Image:
    gray = image.convert("L")
    # Papel um pouco acinzentado e tinta não tão preta.
    gray = gray.point(lambda v: 40 + v * 200 // 255)
    # Inclinação de até 1,5 grau, com fundo da cor do papel.
    gray = gray.rotate(rng.uniform(-1.5, 1.5), resample=Image.Resampling.BICUBIC, expand=False, fillcolor=240)
    # Sujeira: cerca de 0,4% dos pontos ficam cinza-escuros.
    w, h = gray.size
    noise = Image.frombytes("L", (w, h), rng.randbytes(w * h)).point(lambda v: 90 if v < 1 else 255)
    gray = ImageChops.darker(gray, noise)
    return gray.filter(ImageFilter.GaussianBlur(radius=rng.uniform(0.3, 0.7)))


def scan(src: Path, dest: Path) -> None:
    rng = random.Random(_seed(src.name))
    pdf = pdfium.PdfDocument(src)
    c = Canvas(str(dest), pagesize=A4, invariant=1)
    c.setTitle(f"Laudo sintético escaneado {src.stem}")
    c.setAuthor("Health Body · dados sintéticos")
    try:
        for page in pdf:
            image = page.render(scale=DPI / 72).to_pil()
            buf = io.BytesIO()
            scan_page(image, rng).save(buf, "JPEG", quality=rng.randint(55, 75), optimize=False)
            buf.seek(0)
            c.drawImage(ImageReader(buf), 0, 0, width=A4[0], height=A4[1])
            c.showPage()
    finally:
        pdf.close()
    c.save()


def generate(out: Path) -> list[Path]:
    out.mkdir(parents=True, exist_ok=True)
    written = []
    for src in sorted(SRC.glob("*.pdf")):
        name = f"{src.stem}-escaneado"
        pdf = out / f"{name}.pdf"
        scan(src, pdf)
        truth = json.loads(src.with_suffix(".json").read_text(encoding="utf-8"))
        truth["scanned"] = True
        truth["source"] = src.name
        js = out / f"{name}.json"
        js.write_text(json.dumps(truth, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        written += [pdf, js]
    return written


def _digests(files: list[Path]) -> dict[str, str]:
    return {f.name: hashlib.sha256(f.read_bytes()).hexdigest() for f in files}


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--check", action="store_true", help="gera duas vezes e compara byte a byte")
    args = parser.parse_args()
    if args.check:
        with tempfile.TemporaryDirectory() as a, tempfile.TemporaryDirectory() as b:
            first, second = _digests(generate(Path(a))), _digests(generate(Path(b)))
        diff = sorted(n for n in first if first[n] != second.get(n))
        for name in diff:
            print(f"não determinístico: {name}")
        if diff:
            return 1
        print(f"laudos escaneados ok: {len(first) // 2} gerados duas vezes, iguais byte a byte")
        return 0
    if OUT.exists():
        shutil.rmtree(OUT)
    files = generate(OUT)
    print(f"gerados {len(files) // 2} laudos escaneados em {OUT.relative_to(ROOT)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
