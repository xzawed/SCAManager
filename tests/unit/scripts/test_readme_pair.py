"""두 README — 그림 경로가 실재하고, 한글판은 한글 그림을 가리킨다.
The two READMEs: every image path resolves, and the Korean one points at the Korean variants.

README 의 그림은 캡처 스크립트가 다시 찍으면서 이름이 바뀔 수 있다. 깨진 경로는 GitHub 에서 빈 상자로만 보여
리뷰에서 놓치기 쉽다. 한글판이 영문 그림(`x.png`)을 가리키면 글은 한국어인데 화면은 영어가 된다.
"""
import hashlib
import re
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[3]
_READMES = ("README.md", "README.ko.md")
# `![..](경로)` · `<img src="경로">` · `<source srcset="경로">` — 첫 번째 주소만(srcset 의 크기 표기는 버린다)
# markdown images, <img src> and <source srcset> (first URL only)
# 태그 속성 — 따옴표 값은 통째로 건너뛴다(alt 안의 `>` 에서 태그가 끝나지 않게)
# tag attributes; quoted values are skipped whole so a `>` inside alt does not end the tag
_ATTRS = r"""(?:[^>"']|"[^"]*"|'[^']*')*?"""
_IMAGE = re.compile(
    r"!\[[^\]]*\]\(\s*<?([^)\s>]+)>?(?:\s+(?:\"[^\"]*\"|'[^']*'|\([^)]*\)))?\s*\)"
    r"|<img\b" + _ATTRS + r"\bsrc\s*=\s*(?:[\"']([^\"']+)[\"']|([^\s>\"']+))"
    r"|<source\b" + _ATTRS + r"\bsrcset\s*=\s*[\"']([^\"'\s,]+)",
    re.IGNORECASE,
)
# 코드 블록 — ``` 와 ~~~ 둘 다, 연 표시로 닫는다 / fenced code, backticks or tildes, closed by the same marker
_FENCE = re.compile(r"^(```|~~~).*?^\1", re.MULTILINE | re.DOTALL)
# HTML 주석 — GitHub 가 그리지 않는다. 줄 수를 지키려고 줄바꿈만 남긴다.
# HTML comments are not rendered; keep their newlines so line-based readers stay aligned.
_COMMENT = re.compile(r"<!--.*?-->", re.DOTALL)


# 인라인 코드 — 렌더되면 글자일 뿐 그림이 아니다 / inline code renders as text, not an image
_INLINE_CODE = re.compile(r"`[^`\n]*`")


def _drop_comments(text: str) -> str:
    return _COMMENT.sub(lambda m: "\n" * m.group(0).count("\n"), text)


def _text(name: str) -> str:
    return (ROOT / name).read_text(encoding="utf-8")


def image_refs(text: str) -> list[str]:
    """README 글에서 리포 안 그림 경로만 — 바깥 주소(배지 등) · 코드 블록 안은 뺀다.
    Repo-relative image paths in a README, skipping external URLs and fenced code."""
    refs = []
    for match in _IMAGE.finditer(_INLINE_CODE.sub("", _drop_comments(_FENCE.sub("", text)))):
        ref = next(group for group in match.groups() if group)
        if re.match(r"^(?:[a-z][a-z0-9+.-]*:|//|#)", ref, re.IGNORECASE):
            continue
        refs.append(ref.split("#", 1)[0].split("?", 1)[0])
    return refs


def missing_images(text: str, root: Path) -> list[str]:
    """`root` 기준으로 파일이 없는 그림 경로 / image paths with no file under `root`."""
    return [ref for ref in image_refs(text) if not (root / ref).is_file()]


_ON_PURPOSE = "<!-- locale-on-purpose -->"


def is_korean_variant(name: str) -> bool:
    """한글 그림 이름인가 — 캡처 스크립트의 `file_name(stem, "ko")` 꼴(`x.ko.png`), 확장자 바로 앞의 `.ko` 만.
    Whether a file name is the Korean variant the capture script writes."""
    return re.search(r"\.ko\.(?:png|svg|jpe?g|gif|webp)$", name, re.IGNORECASE) is not None


def unmarked_non_korean_images(text: str) -> list[str]:
    """한글판이 가리키는 그림 중 한글 변형이 아닌 것 — 한글 형제가 있든 없든, 다른 로케일이든.
    `<!-- locale-on-purpose -->` 가 붙은 줄(다른 언어 화면 · 영문 로고를 일부러 보이는 곳)만 뺀다.
    Every image in the Korean README that is not a `.ko` variant, except on lines marked on purpose."""
    kept = "\n".join(line for line in text.splitlines() if _ON_PURPOSE not in line)
    return [ref for ref in image_refs(kept) if not is_korean_variant(Path(ref).name)]


def outline_tokens(text: str) -> list[str]:
    """골격 — 문서 순서대로 `##` · `###` · `mermaid` · `img:<경로>`(한글 변형 표기 `.ko` 는 지운다). 코드 블록 안은
    mermaid 여는 줄 말고는 보지 않는다. 두 판이 같은 순서로 같은 것을 놓았는지 견줄 때.
    Ordered outline: headings, mermaid blocks and image slots, with the `.ko` infix normalised."""
    tokens: list[str] = []
    fence, fence_lang, fence_body = None, "", []
    heading_at, print_ = None, _SectionPrint()
    for line in _drop_comments(text).splitlines():
        stripped = line.strip()
        if fence:
            if stripped.startswith(fence):
                if fence_lang == "mermaid":
                    print_.fences.append("mermaid:" + mermaid_signature(fence_body))
                fence = None
            else:
                fence_body.append(line)
            continue
        opener = re.match(r"(```|~~~)(\S*)", stripped)
        if opener:
            fence, fence_lang, fence_body = opener.group(1), opener.group(2), []
            if fence_lang != "mermaid":
                print_.fences.append(fence_lang or "-")
            if opener.group(2) == "mermaid":
                tokens.append("mermaid")
            continue
        heading = re.match(r"(#{2,3}) ", line)
        if heading:
            if heading_at is not None:
                tokens[heading_at] += print_.digest()
            heading_at, print_ = len(tokens), _SectionPrint()
            tokens.append(heading.group(1))
            continue
        print_.read(line)
        tokens += ["img:" + _KO_INFIX.sub(r"\1", ref) for ref in image_refs(line)]
    if heading_at is not None:
        tokens[heading_at] += print_.digest()
    return tokens


def mermaid_signature(lines: list[str]) -> str:
    """Mermaid 블록의 언어 중립 서명 — 종류 줄과, 줄마다 번역되는 글자를 뺀 뼈대를 **순서대로** 잇는다.
    뼈대 = 식별자 · 화살표 모양(점선 · 응답 · 동기) · 구역 키워드(`opt` · `par` · `and` · `end` · `subgraph`)의 자리.
    따옴표 · 괄호 속 라벨, 콜론 뒤 메시지, `as` 별칭, 구역 키워드 뒤 라벨, 제목 · 메모 줄은 번역되므로 뺀다.
    그래서 줄을 구역 밖으로 옮기거나 subgraph 소속 · 화살표 모양을 바꾸면 서명이 바뀐다. 위상은 그대로 두고 라벨 둘만
    맞바꾼 꼴은 번역되는 글자라 언어 중립으로 가릴 수 없어 범위 밖이다.
    A language-neutral signature: the type line plus each line's skeleton in order (identifiers, arrow shapes,
    block keywords), with translated labels removed."""
    body = [line.strip() for line in lines if line.strip() and not line.strip().startswith("%%")]
    if not body:
        return "-"
    skeleton: list[str] = []
    for line in body[1:]:
        if re.match(r"(?:title|Note|note|accTitle|accDescr)\b", line):
            continue
        keyword = re.match(r"(par|and|opt|alt|else|loop|critical|break|rect|end)\b", line)
        if keyword:
            skeleton.append(keyword.group(1))
            continue
        bare = re.sub(r'"[^"]*"', "", line)
        bare = re.sub(r"\[[^\]]*\]|\([^)]*\)|\{[^}]*\}|\|[^|]*\|", "", bare)
        bare = re.sub(r"\bas\b.*$|:.*$", "", bare)
        compact = re.sub(r"\s+", "", bare)
        if compact:
            skeleton.append(compact)
    return body[0] + "|" + ";".join(skeleton)


class _SectionPrint:
    """절의 언어 중립 지문 — 코드 블록 언어 · 표 줄 수 · 링크 대상(그림 · 페이지 안 앵커 제외) · 인라인 코드.
    번역은 바꾸지 않고, 절을 맞바꾸거나 다른 절로 갈아 끼우면 바뀐다. 넷 다 없는 절은 수준으로만 견준다.
    A language-neutral fingerprint of a section: code-block languages, table rows, link targets, inline code."""

    def __init__(self):
        self.fences: list[str] = []
        self.rows = 0
        self.links: set[str] = set()
        self.inline: set[str] = set()

    def read(self, line: str) -> None:
        stripped = line.strip()
        if stripped.startswith("|") and not re.match(r"\|\s*:?-", stripped):
            self.rows += 1
        targets = re.findall(r"(?<!!)\[[^\]]*\]\(([^)\s]+)", line) + re.findall(r'<a\b[^>]*\bhref="([^"]+)"', line)
        self.links |= {target for target in targets if not target.startswith("#")}
        self.inline |= set(re.findall(r"`([^`]+)`", line))

    def digest(self) -> str:
        if not (self.fences or self.rows or self.links or self.inline):
            return ""
        raw = repr((self.fences, self.rows, sorted(self.links), sorted(self.inline)))
        return "@" + hashlib.sha1(raw.encode("utf-8")).hexdigest()[:10]


_KO_INFIX = re.compile(r"\.ko(\.[a-z0-9]+)$")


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
    assert unmarked_non_korean_images(_text("README.ko.md")) == []


def test_detectors_catch_a_wrong_reference(tmp_path):
    """계기 뒤집기 — 한글판이 영문 그림을 가리키거나 없는 그림을 가리키면 잡는다.
    Flip: both detectors fire on a planted wrong reference."""
    shots = tmp_path / "docs" / "readme"
    shots.mkdir(parents=True)
    (shots / "dashboard.png").write_bytes(b"png")
    (shots / "dashboard.ko.png").write_bytes(b"png")
    good = '![대시보드](docs/readme/dashboard.ko.png)\n<img src="docs/readme/dashboard.ko.png">'
    assert unmarked_non_korean_images(good) == []
    assert missing_images(good, tmp_path) == []
    english = "![대시보드](docs/readme/dashboard.png)"
    assert unmarked_non_korean_images(english) == ["docs/readme/dashboard.png"]
    # 한글 형제가 없는 영문 전용 화면 · 다른 로케일 화면도 표식 없이는 잡는다
    # an English-only shot with no Korean sibling, and another locale, are caught too
    assert unmarked_non_korean_images('<img src="docs/readme/theme-light.png">') == ["docs/readme/theme-light.png"]
    assert unmarked_non_korean_images("![일본어](docs/readme/dashboard.ja.png)") == ["docs/readme/dashboard.ja.png"]
    # alt 안의 `>` 뒤에 숨은 영문 그림도 잡는다 / an English image behind a `>` in alt is caught too
    hidden = '<img alt="설정 > 게이트" src="docs/readme/settings.png">'
    assert unmarked_non_korean_images(hidden) == ["docs/readme/settings.png"]
    assert missing_images(hidden, tmp_path) == ["docs/readme/settings.png"]
    # ~~~ 코드 블록 안의 그림은 그림이 아니다 / an image inside a tilde fence is not an image
    assert image_refs("~~~\n![x](docs/readme/x.png)\n~~~\n") == []
    gone = '<picture><source srcset="docs/readme/gone.png" media="(x)"><img src="docs/readme/dashboard.ko.png"></picture>'
    assert missing_images(gone, tmp_path) == ["docs/readme/gone.png"]
    # 일부러 다른 언어 화면을 보이는 줄은 표식으로 뺀다 — 표식이 없는 같은 줄은 잡힌다
    # a line marked as English on purpose is skipped; the same line unmarked is caught
    assert unused_images([good], shots, tmp_path) == ["dashboard.png"]
    assert unused_images([good, english], shots, tmp_path) == []
    on_purpose = '<img src="docs/readme/dashboard.png" alt="English"> <!-- locale-on-purpose -->'
    assert unmarked_non_korean_images(on_purpose) == []
    assert unmarked_non_korean_images(on_purpose.replace(" <!-- locale-on-purpose -->", "")) == [
        "docs/readme/dashboard.png"
    ]


def test_both_readmes_have_the_same_outline():
    """두 판이 같은 골격 — 절 · 하위 절 · 다이어그램 · 그림이 같은 순서로 놓인다. 한쪽에만 더한 절, 자리를 바꾼
    그림은 다른 쪽과 어긋난 것이다. 그림은 한글 변형 표기(`.ko`)를 지운 이름으로 견준다.
    Both READMEs share one ordered outline: headings, diagrams and image slots, `.ko` names normalised."""
    for name in _READMES:
        text = _text(name)
        tokens = outline_tokens(text)
        kinds = {token.split(":", 1)[0].split("@", 1)[0] for token in tokens}
        assert kinds == {"##", "###", "mermaid", "img"}, f"{name} 골격의 한 축이 비었다 — 계기가 비었다: {kinds}"
        # 절 지문이 실제로 붙었다 — 지문 없는 머리만 남으면 절 맞바꿈을 못 본다
        # section fingerprints are present; without them swapped sections go unseen
        assert sum("@" in token for token in tokens) > len([t for t in tokens if t.startswith("#")]) // 2, name
        # 줄 단위로 읽은 그림 수가 문서 전체에서 찾은 그림 수와 같다 — 여러 줄에 걸친 태그를 놓치지 않았다
        # the per-line reading found every image the whole-text reading found
        assert sum(t.startswith("img:") for t in outline_tokens(text)) == len(image_refs(text)), name
    assert outline_tokens(_text("README.ko.md")) == outline_tokens(_text("README.md"))


def test_outline_tokens_catch_order_and_variant():
    """계기 뒤집기 — 그림 두 장의 자리를 바꾸거나, 절을 옮기면 골격이 달라진다. `.ko` 변형은 같은 자리로 본다.
    코드 블록 안의 `##` 는 머리가 아니다."""
    base = ("## a\n![x](docs/readme/x.png)\n### b\n```mermaid\nflowchart LR\n```\n"
            '<img src="docs/readme/y.png">\n```bash\n## not a heading\n```\n')
    assert [token.split("@")[0] for token in outline_tokens(base)] == [
        "##", "img:docs/readme/x.png", "###", "mermaid", "img:docs/readme/y.png"]
    assert outline_tokens(base.replace("x.png", "x.ko.png")) == outline_tokens(base)
    swapped = base.replace("x.png", "TMP").replace("y.png", "x.png").replace("TMP", "y.png")
    assert outline_tokens(swapped) != outline_tokens(base)
    moved = base.replace("### b\n", "").replace("## a\n", "## a\n### b\n")
    assert outline_tokens(moved) != outline_tokens(base)
    assert outline_tokens(base.replace("x.png", "x.ja.png")) != outline_tokens(base)


def test_outline_sees_two_sections_swapped():
    """절 지문 — 같은 수준의 절 둘을 맞바꾸거나 한 절을 다른 내용으로 갈아 끼우면 골격이 달라진다. 머리 글만 번역하면 같다.
    Swapped or replaced same-level sections change the outline; translating a heading does not."""
    docker = "### Docker\n```bash\ndocker build .\n```\n"
    railway = "### Railway\nSet `APP_BASE_URL` in the [dashboard](docs/deploy.md).\n"
    settings = "### Settings\n| a | b |\n|---|---|\n| 1 | 2 |\n"
    base = "## Run\n" + docker + railway + settings
    assert outline_tokens(base.replace("### Docker", "### 도커")) == outline_tokens(base)
    assert outline_tokens("## Run\n" + railway + docker + settings) != outline_tokens(base)
    assert outline_tokens("## Run\n" + docker + settings + railway) != outline_tokens(base)
    assert outline_tokens(base.replace("`APP_BASE_URL`", "`DATABASE_URL`")) != outline_tokens(base)
    assert outline_tokens(base.replace("| 1 | 2 |\n", "")) != outline_tokens(base)
    # ~~~ 다이어그램도 다이어그램이고, ~~~ 안의 머리는 머리가 아니다 / tilde fences count, and hide headings
    tilde = "## a\n~~~mermaid\nflowchart LR\n~~~\n~~~\n## not a heading\n~~~\n"
    assert [token.split("@")[0] for token in outline_tokens(tilde)] == ["##", "mermaid"]


def test_an_unquoted_image_source_is_read():
    """따옴표 없는 `src` 도 그림이다 — 놓치면 깨진 경로도 쓰지 않는 그림도 못 잰다."""
    assert image_refs("<img src=docs/readme/x.png alt=x>") == ["docs/readme/x.png"]
    assert image_refs("<img width=10 src=docs/readme/y.png>") == ["docs/readme/y.png"]


# witness-corpus: README 가 그림을 넣는 서로 다른 표기 — GitHub 마크다운 · HTML 이 받는 꼴(테마별 `#gh-dark-mode-only`,
# 꺾쇠로 감싼 경로, 제목 붙은 마크다운, 속성이 앞선 img, 홑따옴표, srcset 의 크기 표기)
_IMAGE_FORMS = [
    ('![Dashboard](docs/readme/a.png "Dashboard")', "docs/readme/a.png"),
    ("![Dashboard](<docs/readme/b.png>)", "docs/readme/b.png"),
    ("![Dark](docs/readme/c.png#gh-dark-mode-only)", "docs/readme/c.png"),
    ('<img width="49%" alt="Settings" src="docs/readme/d.png">', "docs/readme/d.png"),
    ("<img src='docs/readme/e.png' alt='x'>", "docs/readme/e.png"),
    ('<source media="(prefers-color-scheme: dark)" srcset="docs/readme/f.svg 2x, docs/readme/g.svg">',
     "docs/readme/f.svg"),
    ("<IMG SRC=docs/readme/h.png>", "docs/readme/h.png"),
    ('<img alt="Settings > Gate" src="docs/readme/i.png">', "docs/readme/i.png"),
    ("<img alt='a > b' width=\"50%\" src='docs/readme/j.png'>", "docs/readme/j.png"),
    ("![Gate](docs/readme/k.png 'the gate')", "docs/readme/k.png"),
    ("![Gate](docs/readme/l.png (the gate))", "docs/readme/l.png"),
    ('<picture><source srcset="docs/readme/m.svg" media="(x > 1)"></picture>', "docs/readme/m.svg"),
]


@pytest.mark.parametrize("markup, expected", _IMAGE_FORMS)
def test_every_image_form_is_read(markup, expected):
    assert image_refs(markup) == [expected]


# witness-corpus: GitHub 가 그리지 않는 HTML 주석 속 그림 — 한 줄 주석, 여러 줄 주석, 칸 안 주석, 마크다운 그림, 주석 뒤에
# 이어지는 진짜 그림(이것만 센다)
_HIDDEN_IMAGE_FORMS = [
    ('<!-- <img src="docs/readme/repo.png"> -->', []),
    ('<!--\n<img src="docs/readme/repo.png" alt="x">\n-->', []),
    ('<td width="50%"><!-- <img src="docs/readme/repo.ko.png" alt="저장소"> --></td>', []),
    ("<!-- ![Repo](docs/readme/repo.png) -->", []),
    ('<!-- old --> <img src="docs/readme/repo.png">', ["docs/readme/repo.png"]),
]


@pytest.mark.parametrize("markup, expected", _HIDDEN_IMAGE_FORMS)
def test_an_image_inside_an_html_comment_is_not_counted(markup, expected):
    assert image_refs(markup) == expected


def test_a_commented_out_image_leaves_the_outline():
    """여러 줄 주석으로 숨긴 그림은 골격의 그림 자리에서도 빠진다 / hidden images leave the outline too."""
    assert outline_tokens('## A\n<!--\n<img src="docs/readme/repo.png">\n-->\n') == ["##"]


def _capture_module():
    import sys  # noqa: PLC0415

    sys.path.insert(0, str(ROOT / "scripts"))
    import capture_readme_hero  # noqa: PLC0415 — scripts/ 의 캡처 스크립트 / the capture script
    import readme_previews  # noqa: PLC0415

    return capture_readme_hero, readme_previews


def _produced_images() -> set[str]:
    """캡처 스크립트가 찍는 파일 이름 전부 — 화면 표 × 로케일, 재현 화면 × README 로케일.
    Every file name the capture script writes."""
    cap, previews = _capture_module()
    names = {cap.file_name(shot.stem, locale) for shot in cap.SHOTS for locale in shot.locales}
    return names | {cap.file_name(f"preview-{channel}", locale)
                    for channel in previews.CHANNELS for locale in cap._PREVIEW_LOCALES}  # pylint: disable=protected-access


def test_the_capture_table_makes_only_images_a_readme_shows():
    """닫기 — 캡처 표가 찍는 그림은 모두 어느 README 가 쓰고, README 그림은 모두 캡처 표나 손으로 그린 배너에서 온다.
    표에만 남은 화면은 다시 찍을 때마다 쓰지 않는 그림을 쌓는다.
    Closure: every captured file is used by a README, and every README image is captured or a hand-made banner."""
    used = {Path(ref).name for name in _READMES for ref in image_refs(_text(name))}
    produced = _produced_images()
    assert produced and used
    assert sorted(produced - used) == []
    assert sorted(used - produced) == ["banner-dark.svg", "banner-light.svg"]


def test_korean_variant_names_match_what_the_capture_writes():
    """한글 그림 판정은 캡처 스크립트가 실제로 쓰는 이름과 맞는다 — ko 로케일 이름만 한글 변형이다.
    The Korean-variant check agrees with the names the capture script writes."""
    cap, _ = _capture_module()
    stems = {shot.stem for shot in cap.SHOTS}
    assert stems
    for stem in stems:
        for locale in ("en", "ko", "ja"):
            assert is_korean_variant(cap.file_name(stem, locale)) == (locale == "ko"), (stem, locale)
    assert not is_korean_variant("banner-dark.svg")
    assert not is_korean_variant("notes.ko.backup")


def test_image_refs_skip_external_urls_and_code_blocks():
    text = (
        "![badge](https://img.shields.io/x)\n"
        "```md\n![in code](docs/readme/nope.png)\n```\n"
        "![local](docs/readme/a.png \"title\")\n"
    )
    assert image_refs(text) == ["docs/readme/a.png"]


def test_en_readme_uses_no_korean_images():
    """영문판은 한글 그림을 가리키지 않는다(한글판 줄을 복사해 붙인 실수) — 여러 언어 화면을 일부러 보이는 표식 줄만 뺀다.
    The English README shows no `.ko` image except on a line marked on purpose."""
    kept = "\n".join(line for line in _text("README.md").splitlines() if _ON_PURPOSE not in line)
    assert image_refs(kept)
    assert [ref for ref in image_refs(kept) if is_korean_variant(Path(ref).name)] == []
    planted = kept + '\n<img src="docs/readme/dashboard.ko.png">\n'
    assert [ref for ref in image_refs(planted) if is_korean_variant(Path(ref).name)] == ["docs/readme/dashboard.ko.png"]


def test_an_image_written_in_inline_code_is_not_counted():
    """인라인 코드 속 태그는 렌더되면 글자다 — 그림으로 세면 렌더되지 않는 언급이 닫기를 통과시킨다.
    A tag inside inline code renders as text and is not an image."""
    assert image_refs('Write `<img src="docs/readme/repo.png">` to embed.') == []
    assert image_refs('`code` then <img src="docs/readme/repo.png">') == ["docs/readme/repo.png"]


def _section_groups(text: str) -> list[tuple[str, ...]]:
    """골격을 머리마다 끊은 무리 — 머리 토큰과 그 절의 다이어그램 · 그림 자리 / the outline cut at each heading."""
    groups: list[list[str]] = []
    for token in outline_tokens(text):
        if token.startswith("#"):
            groups.append([token])
        elif groups:
            groups[-1].append(token)
    return [tuple(group) for group in groups]


def test_real_sections_are_told_apart():
    """실제 README 에서 내용이 있는 절은 서로 다른 무리다 — 한쪽 판에서 둘을 맞바꾸면 골격이 달라진다.
    지문도 그림도 다이어그램도 없는 글만의 절은 수준으로만 견준다(한계).
    In the real README every section with content has its own group, so swapping two changes the outline."""
    groups = _section_groups(_text("README.md"))
    rich = [group for group in groups if len(group) > 1 or "@" in group[0]]
    assert rich
    duplicates = sorted({group for group in rich if rich.count(group) > 1})
    assert duplicates == []


def test_swapping_two_real_diagram_sections_changes_the_outline():
    """뒤집기 — 실제 README 에서 다이어그램만 하나씩 든 두 절을 맞바꾸면 골격이 달라진다.
    Flip: swapping two real diagram-only sections changes the outline."""
    text = _text("README.md")
    start_a = text.index("### One commit, start to finish")
    start_b = text.index("### What the pipeline checks")
    end_b = text.index("\n### ", start_b + 5) + 1
    swapped = text[:start_a] + text[start_b:end_b] + text[start_a:start_b] + text[end_b:]
    assert swapped != text
    assert outline_tokens(swapped) != outline_tokens(text)


def test_rewiring_a_diagram_edge_changes_the_outline():
    """뒤집기 — 한글판 다이어그램의 간선 하나를 다른 노드로 바꿔 달면 골격이 영문판과 달라진다.
    Flip: pointing one edge of a Korean diagram at another node makes the outlines differ."""
    text = _text("README.ko.md")
    edge = re.search(r"^(\s*)([A-Za-z_]\w*)(\s*-->\s*)([A-Za-z_]\w*)", text, re.MULTILINE)
    assert edge, "한글판에서 간선을 못 찾았다 — 계기가 비었다"
    rewired = text[:edge.start(4)] + edge.group(2) + text[edge.end(4):]
    assert rewired != text
    assert outline_tokens(rewired) != outline_tokens(_text("README.md"))
    assert outline_tokens(text) == outline_tokens(_text("README.md"))


def test_the_mermaid_signature_keeps_blocks_and_arrow_shapes():
    """뒤집기 — 번역만 하면 서명이 같고, 줄을 구역 밖으로 옮기거나 subgraph 소속 · 화살표 모양을 바꾸면 달라진다.
    Flip: a translation keeps the signature; moving a line out of a block, changing subgraph membership or an
    arrow shape changes it."""
    seq = ["sequenceDiagram", "participant G as GitHub", "opt pull requests only", "G->>H: act", "end",
           "W-->>H: reply"]
    seq_ko = ["sequenceDiagram", "participant G as 깃허브", "opt PR 일 때만", "G->>H: 행동", "end", "W-->>H: 응답"]
    assert mermaid_signature(seq_ko) == mermaid_signature(seq)
    moved = ["sequenceDiagram", "participant G as 깃허브", "opt PR 일 때만", "end", "G->>H: 행동", "W-->>H: 응답"]
    assert mermaid_signature(moved) != mermaid_signature(seq)
    assert mermaid_signature(seq_ko[:-1] + ["W->>H: 응답"]) != mermaid_signature(seq)
    flow = ["flowchart LR", 'subgraph app ["App"]', 'a["A"]', "end", 'b["B"]', "a -.->|calls| b"]
    flow_ko = ["flowchart LR", 'subgraph app ["앱"]', 'a["가"]', "end", 'b["나"]', "a -.->|부름| b"]
    assert mermaid_signature(flow_ko) == mermaid_signature(flow)
    outside = ["flowchart LR", 'subgraph app ["앱"]', "end", 'a["가"]', 'b["나"]', "a -.->|부름| b"]
    assert mermaid_signature(outside) != mermaid_signature(flow)
    solid = flow_ko[:-1] + ['a -- "부름" --> b']
    assert mermaid_signature(solid) != mermaid_signature(flow)


def test_the_capture_closure_flips():
    """뒤집기 — README 에 캡처 표에 없는 그림을 심으면 «찍지 않는 그림» 이 되고, 찍는 그림 하나를 두 판에서 모두
    빼면 «쓰지 않는 그림» 이 된다. 판독기(`image_refs`)부터 거친다.
    Flip, through the reader: a planted image is unproduced; an image dropped from both READMEs is unused."""
    texts = [_text(name) for name in _READMES]
    produced = _produced_images()

    def used(docs):
        return {Path(ref).name for doc in docs for ref in image_refs(doc)}

    planted = [texts[0] + '\n<img src="docs/readme/ghost.png" alt="">\n'] + texts[1:]
    assert "ghost.png" in used(planted) - produced
    victim = sorted(produced & used(texts))[0]
    dropped = [re.sub(r"docs/readme/" + re.escape(victim), "docs/readme/banner-light.svg", doc) for doc in texts]
    assert victim in produced - used(dropped)
    assert victim not in produced - used(texts)
