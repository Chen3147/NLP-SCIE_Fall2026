import json
import re
import subprocess
import unicodedata
from pathlib import Path

PROJECT = Path(__file__).resolve().parent
MATERIALS = PROJECT.parent / "光电材料"
ARTIFACTS = PROJECT / "artifacts"
CHAPTERS = tuple(f"第{number}章" for number in "一二三四五六")
BOOK_TITLE = "半导体物理学（第 8 版）"
LECTURES = {f"lecture-{i}": MATERIALS / f"{chapter}.pdf" for i, chapter in enumerate(CHAPTERS, 1)}
BOOK_MATCHES = sorted(MATERIALS.glob("半导体物理学(第8版)*.pdf"))
BOOK = BOOK_MATCHES[0] if len(BOOK_MATCHES) == 1 else None


def pdf_text(path, first=None, last=None):
    command = ["pdftotext", "-layout", "-enc", "UTF-8"]
    if first is not None:
        command += ["-f", str(first), "-l", str(last if last is not None else first)]
    return subprocess.run(
        command + [str(path), "-"], check=True, capture_output=True, text=True
    ).stdout


def pdf_pages(path):
    return pdf_text(path).removesuffix("\f").split("\f")


def render_page(path, page):
    return subprocess.run(
        ["pdftoppm", "-f", str(page), "-l", str(page), "-r", "135", "-png", str(path)],
        check=True, capture_output=True,
    ).stdout


def normalized(text):
    return unicodedata.normalize("NFKC", text).replace("−", "-")


def compact(text):
    return re.sub(r"[\s‐‑–-]+", "", normalized(text)).casefold()


def load_textbook_concepts():
    return json.loads((PROJECT / "textbook_concepts.json").read_text(encoding="utf-8"))


def textbook_links(question, cited_sections=()):
    haystacks = [compact(question), *(compact(section) for section in cited_sections)]
    matches = []
    for concept in load_textbook_concepts():
        aliases = [compact(alias) for alias in [concept["name"], *concept["aliases"]]]
        score = max(
            ((not i, len(alias)) for i, text in enumerate(haystacks) for alias in aliases if alias in text),
            default=(False, 0),
        )
        if score[1]:
            matches.append((score, concept))
    matches.sort(key=lambda entry: (-entry[0][0], -entry[0][1], entry[1]["pdf_page"]))
    return [concept for _, concept in matches[:3]]
