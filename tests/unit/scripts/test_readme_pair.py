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


def english_variants_in_korean(text: str, root: Path) -> list[str]:
    """한글판이 가리키는 `x.png` 중 `x.ko.png` 가 있는 것 — 한글 그림이 있는데 영문을 쓴 곳.
    Images the Korean README uses although a `.ko` variant exists."""
    wrong = []
    for ref in image_refs(text):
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


def test_image_refs_skip_external_urls_and_code_blocks():
    text = (
        "![badge](https://img.shields.io/x)\n"
        "```md\n![in code](docs/readme/nope.png)\n```\n"
        "![local](docs/readme/a.png \"title\")\n"
    )
    assert image_refs(text) == ["docs/readme/a.png"]
