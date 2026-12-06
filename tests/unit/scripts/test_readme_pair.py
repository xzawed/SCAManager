"""두 README — 그림 경로가 실재하고, 한글판은 한글 그림을 가리킨다.
The two READMEs: every image path resolves, and the Korean one points at the Korean variants.

README 의 그림은 캡처 스크립트가 다시 찍으면서 이름이 바뀔 수 있다. 깨진 경로는 GitHub 에서 빈 상자로만 보여
리뷰에서 놓치기 쉽다. 한글판이 영문 그림(`x.png`)을 가리키면 글은 한국어인데 화면은 영어가 된다.
"""
import re
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[3]
_READMES = ("README.md", "README.ko.md")
# `![..](경로)` · `<img src="경로">` · `<source srcset="경로">` — 첫 번째 주소만(srcset 의 크기 표기는 버린다)
# markdown images, <img src> and <source srcset> (first URL only)
_IMAGE = re.compile(
    r"!\[[^\]]*\]\(\s*<?([^)\s>]+)>?(?:\s+\"[^\"]*\")?\s*\)"
    r"|<img\b[^>]*?\bsrc\s*=\s*[\"']([^\"']+)[\"']"
    r"|<source\b[^>]*?\bsrcset\s*=\s*[\"']([^\"'\s,]+)",
    re.IGNORECASE,
)
_FENCE = re.compile(r"^```.*?^```", re.MULTILINE | re.DOTALL)


def _text(name: str) -> str:
    return (ROOT / name).read_text(encoding="utf-8")


def image_refs(text: str) -> list[str]:
    """README 글에서 리포 안 그림 경로만 — 바깥 주소(배지 등) · 코드 블록 안은 뺀다.
    Repo-relative image paths in a README, skipping external URLs and fenced code."""
    refs = []
    for match in _IMAGE.finditer(_FENCE.sub("", text)):
        ref = next(group for group in match.groups() if group)
        if re.match(r"^(?:[a-z][a-z0-9+.-]*:|//|#)", ref, re.IGNORECASE):
            continue
        refs.append(ref.split("#", 1)[0].split("?", 1)[0])
    return refs


def missing_images(text: str, root: Path) -> list[str]:
    """`root` 기준으로 파일이 없는 그림 경로 / image paths with no file under `root`."""
    return [ref for ref in image_refs(text) if not (root / ref).is_file()]


_ON_PURPOSE = "<!-- en-on-purpose -->"


def english_variants_in_korean(text: str, root: Path) -> list[str]:
    """한글판이 가리키는 `x.png` 중 `x.ko.png` 가 있는 것 — 한글 그림이 있는데 영문을 쓴 곳.
    `<!-- en-on-purpose -->` 가 붙은 줄(다른 언어 화면을 일부러 보이는 곳)은 뺀다.
    Images the Korean README uses although a `.ko` variant exists, except lines marked on purpose."""
    kept = "\n".join(line for line in text.splitlines() if _ON_PURPOSE not in line)
    wrong = []
    for ref in image_refs(kept):
        path = Path(ref)
        if ".ko." in path.name:
            continue
        if (root / path.with_name(f"{path.stem}.ko{path.suffix}")).is_file():
            wrong.append(ref)
    return wrong


def outline(text: str) -> tuple[int, int, int, int]:
    """골격 — (`##` 수, `###` 수, mermaid 블록 수, 그림 수). 두 판이 같은 모양인지 견줄 때.
    Shape of a README: (## count, ### count, mermaid blocks, images)."""
    body = _FENCE.sub("", text)
    return (
        len(re.findall(r"^## ", body, re.MULTILINE)),
        len(re.findall(r"^### ", body, re.MULTILINE)),
        len(re.findall(r"^```mermaid\s*$", text, re.MULTILINE)),
        len(image_refs(text)),
    )


@pytest.mark.parametrize("readme", _READMES)
def test_readme_images_resolve(readme):
    text = _text(readme)
    assert image_refs(text), f"{readme}: 그림을 하나도 못 찾았다 — 계기가 비었다"
    assert missing_images(text, ROOT) == []


def unused_images(texts: list[str], folder: Path, root: Path) -> list[str]:
    """`folder` 의 그림 중 어느 README 도 가리키지 않는 것 — 캡처 표에 남은 화면이 다시 찍혀 쌓인다.
    Images in `folder` no README references."""
    used = {(root / ref).resolve() for text in texts for ref in image_refs(text)}
    return sorted(p.name for p in folder.iterdir() if p.is_file() and p.resolve() not in used)


def test_every_readme_image_is_used():
    assert unused_images([_text(name) for name in _READMES], ROOT / "docs" / "readme", ROOT) == []


def test_ko_readme_uses_ko_variants():
    assert english_variants_in_korean(_text("README.ko.md"), ROOT) == []


def test_detectors_catch_a_wrong_reference(tmp_path):
    """계기 뒤집기 — 한글판이 영문 그림을 가리키거나 없는 그림을 가리키면 잡는다.
    Flip: both detectors fire on a planted wrong reference."""
    shots = tmp_path / "docs" / "readme"
    shots.mkdir(parents=True)
    (shots / "dashboard.png").write_bytes(b"png")
    (shots / "dashboard.ko.png").write_bytes(b"png")
    good = '![대시보드](docs/readme/dashboard.ko.png)\n<img src="docs/readme/dashboard.ko.png">'
    assert english_variants_in_korean(good, tmp_path) == []
    assert missing_images(good, tmp_path) == []
    english = "![대시보드](docs/readme/dashboard.png)"
    assert english_variants_in_korean(english, tmp_path) == ["docs/readme/dashboard.png"]
    gone = '<picture><source srcset="docs/readme/gone.png" media="(x)"><img src="docs/readme/dashboard.ko.png"></picture>'
    assert missing_images(gone, tmp_path) == ["docs/readme/gone.png"]
    # 일부러 다른 언어 화면을 보이는 줄은 표식으로 뺀다 — 표식이 없는 같은 줄은 잡힌다
    # a line marked as English on purpose is skipped; the same line unmarked is caught
    assert unused_images([good], shots, tmp_path) == ["dashboard.png"]
    assert unused_images([good, english], shots, tmp_path) == []
    on_purpose = '<img src="docs/readme/dashboard.png" alt="English"> <!-- en-on-purpose -->'
    assert english_variants_in_korean(on_purpose, tmp_path) == []
    assert english_variants_in_korean(on_purpose.replace(" <!-- en-on-purpose -->", ""), tmp_path) == [
        "docs/readme/dashboard.png"
    ]


def test_both_readmes_have_the_same_outline():
    """두 판이 같은 골격 — 절 · 하위 절 · 다이어그램 · 그림 수가 같다. 한쪽에만 더한 절은 다른 쪽에서 빠진 것이다.
    Both READMEs share one outline: section, subsection, diagram and image counts."""
    english = outline(_text("README.md"))
    assert all(english), f"README.md 골격의 한 축이 0 이다 — 계기가 비었다: {english}"
    assert outline(_text("README.ko.md")) == english


def test_outline_counts_each_axis():
    """계기 뒤집기 — 축마다 하나씩 더하면 그 축만 늘고, 코드 블록 안의 `##` 는 세지 않는다."""
    base = "## a\n### b\n```mermaid\nflowchart LR\n```\n![i](docs/readme/i.png)\n"
    assert outline(base) == (1, 1, 1, 1)
    assert outline(base + "## c\n") == (2, 1, 1, 1)
    assert outline(base + "```bash\n## not a heading\n```\n") == (1, 1, 1, 1)
    assert outline(base + '<img src="docs/readme/j.png">\n') == (1, 1, 1, 2)


def test_image_refs_skip_external_urls_and_code_blocks():
    text = (
        "![badge](https://img.shields.io/x)\n"
        "```md\n![in code](docs/readme/nope.png)\n```\n"
        "![local](docs/readme/a.png \"title\")\n"
    )
    assert image_refs(text) == ["docs/readme/a.png"]
