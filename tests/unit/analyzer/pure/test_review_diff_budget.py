"""한도를 넘는 변경에서 AI 리뷰가 볼 부분을 고르는 규칙 ([WBS] #2119 P2-3).

이름순으로 앞선 파일이 한도를 다 쓰면 정작 제품 코드를 못 본다 — 제품 코드를 먼저, 그 안에서는 고르게 나눈다.
Which parts of an oversized change the AI review sees: product code first, shared evenly between files.
"""
from __future__ import annotations

import pytest

from src.analyzer.pure.review_prompt import MAX_DIFF_CHARS, build_review_blocks, build_review_prompt


def _diff(patches):
    """두 빌더가 프롬프트에 실은 diff — 서로 같아야 한다. / The diff both builders put in the prompt; they must agree."""
    single = build_review_prompt("m", patches)[0]
    blocks = build_review_blocks("m", patches)[1]
    found = []
    for text in (single, blocks):
        starts = [text.index(f"--- {name}\n") for name, _ in patches if f"--- {name}\n" in text]
        found.append(text[min(starts):])
    assert found[0] == found[1]
    return found[0]


def _patch(char: str, size: int) -> str:
    line = f"+{char * 48}\n"
    return "@@ -1 +1 @@\n" + line * (size // len(line))


def _seen(text: str, char: str) -> int:
    return text.count(char * 48)


def test_a_change_within_the_limit_is_sent_unchanged():
    """한도 안이면 글자 하나 바뀌지 않는다 — 순서도, 표식도. / Within the limit nothing changes."""
    patches = [("docs/a.md", "@@ @@\n+d"), ("tests/test_a.py", "@@ @@\n+t"), ("src/a.py", "@@ @@\n+s")]
    assert "\n".join(f"--- {name}\n{patch}" for name, patch in patches) in build_review_prompt("m", patches)[0]


def test_the_limit_itself_is_not_cut():
    """딱 한도인 변경은 자르지 않고, 한 글자 넘으면 자른다. / Exactly at the limit is whole; one more is cut."""
    head = "--- src/a.py\n"
    whole = "x" * (MAX_DIFF_CHARS - len(head))
    assert head + whole in build_review_prompt("m", [("src/a.py", whole)])[0]
    assert head + whole not in build_review_prompt("m", [("src/a.py", whole + "x")])[0]


@pytest.mark.parametrize("first", ["README.md", "docs/z.md", "package-lock.json", "a.snap", "static/app.min.js",
                                   "CHANGELOG.rst", "poetry.lock", "e2e/README.md"])
def test_text_and_generated_files_wait_for_product_code(first):
    """이름이 앞선 글 · 생성물이 한도를 다 쓰지 않는다. / Prose and generated files cannot crowd product code out."""
    text = _diff([(first, _patch("D", 40_000)), ("src/z.py", _patch("P", 9_000))])
    assert _seen(text, "P") == 9_000 // 50
    assert _seen(text, "D") > 0, "남는 몫은 뒤 단계가 쓴다"


@pytest.mark.parametrize("config", [".github/workflows/ci.yml", "package.json", "pyproject.toml", "app.vue", "Makefile",
                                    "requirements.txt", "CMakeLists.txt", "api/openapi.spec.yaml"])
def test_settings_and_unknown_files_count_as_product(config):
    """CI · 의존성 설정과 모르는 확장자는 뒤로 미루지 않는다. / Settings and unknown extensions are not demoted."""
    text = _diff([("AAA.md", _patch("D", 40_000)), (config, _patch("P", 9_000))])
    assert _seen(text, "P") == 9_000 // 50


# witness-corpus: 생성물 · 글 · 시험인데 경로로는 알아보지 못해 제품 코드로 세는 파일 — «알려진 한계»(protobuf · 번들러 · 흔한 이름)
_NOT_RECOGNISED = ["api/service.pb.go", "api/service_pb2.py", "dist/bundle.js", "db/schema.generated.ts", "CHANGELOG",
                   "LICENSE.txt", "conftest.py", "src/fixtures/users.py"]


@pytest.mark.parametrize("name", _NOT_RECOGNISED)
def test_a_file_the_rules_miss_cannot_hide_product_code(name):
    """알아보지 못한 생성물은 제품 코드와 자리를 나눌 뿐, 다 차지하지 못한다. / A missed one shares, never hides."""
    text = _diff([(name, _patch("G", 60_000)), ("src/z.py", _patch("P", 60_000))])
    assert abs(_seen(text, "P") - _seen(text, "G")) <= 1
    assert _seen(text, "P") > 100


@pytest.mark.parametrize("name", ["scripts/e2e_budget.py", "scripts/check_test_count_sync.py", "src/ab_test/assign.py",
                                  "src/latest/view.ts", "src/contest.go", "lib/test-runner/index.js", "specs/orders.proto"])
def test_a_product_file_named_after_tests_is_not_dropped(name):
    """이름에 시험 낱말이 들었을 뿐인 제품 파일이, 앞선 시험들에 밀려 통째로 빠지지 않는다.
    A product file that merely mentions tests in its name is not pushed out by the tests before it."""
    patches = [(f"e2e/test_{i}.py", _patch("T", 430)) for i in range(8)]
    text = _diff([*patches, (name, _patch("N", 1_200)), ("src/worker/pipeline.py", _patch("P", 60_000))])
    assert _seen(text, "N") == 1_200 // 50


@pytest.mark.parametrize("name", ["src/components/SpeedTest.tsx", "static/css/speed-test.css", "templates/ab_test.html",
                                  "src/ABTest/assign.py", "src/e2e/encrypt.ts", "src/services/test_notification.py"])
@pytest.mark.parametrize("before", [8, 14])
def test_a_file_mistaken_for_a_test_still_shows_its_start(name, before):
    """이름만으로는 다 가려낼 수 없다 — 시험으로 잘못 세어도, 앞에 시험이 여럿이어도 앞부분은 보인다.
    Names cannot settle every case: a file mistaken for a test still shows its start behind many tests."""
    patches = [(f"e2e/test_{i:02}.py", _patch("T", 3_000)) for i in range(before)]
    text = _diff([*patches, (name, _patch("N", 1_200)), ("src/worker/pipeline.py", _patch("P", 60_000))])
    assert _seen(text, "N") >= 5
    assert _seen(text, "P") > MAX_DIFF_CHARS // 2 // 50, "제품 코드가 자리의 절반은 넘게 가진다"


@pytest.mark.parametrize("count", [25, 30])
def test_thirty_product_files_all_show_even_with_many_tests(count):
    """시험이 많아도 제품 파일은 30개까지 하나도 빠지지 않는다. / Many tests never push out one of 30 product files."""
    patches = [(f"e2e/test_{i:02}.py", _patch("T", 3_000)) for i in range(40)]
    text = _diff([*patches, *((f"src/{i:02}.py", _patch("P", 3_000)) for i in range(count))])
    assert text.count("--- src/") == count


def test_many_tests_cannot_take_most_of_the_room():
    """시험이 아주 많아도 제품 코드가 자리의 대부분을 지킨다. / However many tests, product code keeps most of the room."""
    patches = [(f"tests/test_{i:03}.py", _patch("T", 3_000)) for i in range(200)]
    text = _diff([*patches, ("src/z.py", _patch("P", 60_000))])
    assert _seen(text, "P") * 50 > MAX_DIFF_CHARS * 0.58


@pytest.mark.parametrize("name", ["tests/unit/test_a.py", "e2e/helpers/server.py", "src/__tests__/a.jsx", "pkg/a_test.go",
                                  "src/app.spec.ts", "src/app.test.tsx", "App.Tests/OrderTests.cs", "MyAppTests/a.swift",
                                  "spec/models/user_spec.rb", "src/test/java/AFixture.java", "tests/data/big.json"])
def test_real_tests_do_not_take_the_product_room(name):
    """시험은 여러 꼴로 이름이 붙어도 제 몫 안에 머문다. / Tests stay in their own part, whatever their naming style."""
    text = _diff([(name, _patch("T", 60_000)), ("src/z.py", _patch("P", 60_000))])
    assert _seen(text, "P") > 3 * _seen(text, "T") > 100


def test_files_of_one_kind_share_the_room():
    """큰 파일 하나가 뒤 파일을 가리지 않고, 작은 파일은 통째로 보인다. / A big file cannot hide the ones after it."""
    text = _diff([("src/a.py", _patch("A", 60_000)), ("src/b.py", _patch("B", 1_000)), ("src/c.py", _patch("C", 60_000))])
    assert _seen(text, "B") == 1_000 // 50
    assert abs(_seen(text, "A") - _seen(text, "C")) <= 1
    assert _seen(text, "A") > 100


def test_tests_keep_a_part_of_the_room():
    """시험 점수도 같은 diff 로 매기므로, 제품 코드가 넘쳐도 시험에 몫을 남긴다. / The test score needs some tests."""
    text = _diff([("src/a.py", _patch("P", 60_000)), ("tests/test_a.py", _patch("T", 60_000))])
    assert 50 <= _seen(text, "T") <= MAX_DIFF_CHARS // 5 // 48
    assert _seen(text, "P") > 3 * _seen(text, "T")


def test_room_kept_for_tests_is_not_wasted():
    """시험이 작으면 남긴 몫을 제품 코드가 쓴다. / Unused test room goes back to product code."""
    text = _diff([("src/a.py", _patch("P", 60_000)), ("tests/test_a.py", _patch("T", 500))])
    assert _seen(text, "T") == 10
    assert _seen(text, "P") * 50 > MAX_DIFF_CHARS - 1_000


def test_a_cut_file_says_so_and_ends_on_a_whole_line():
    """잘린 파일에만 표식이 붙는다 — 없으면 모델이 미완성 코드로 읽는다. / Only a cut file carries the marker."""
    text = _diff([("src/a.py", _patch("A", 60_000)), ("src/b.py", _patch("B", 1_000))])
    cut, whole = text[:text.index("--- src/b.py")], text[text.index("--- src/b.py"):]
    assert "omitted" in cut and "omitted" not in whole
    kept = [line for line in cut.splitlines() if line.startswith("+")]
    assert {len(line) for line in kept} == {49}


@pytest.mark.parametrize("count", [40, 41, 300, 2_000])
def test_hundreds_of_files_stay_within_the_limit_with_readable_pieces(count):
    """파일이 아주 많으면 조각내지 않고 앞에서부터 읽을 만한 크기로 싣는다. / Many files: fewer, readable pieces."""
    text = _diff([(f"src/{i:04}.py", _patch("P", 2_000)) for i in range(count)])
    body = text[:text.rindex("P") + 1]
    assert len(body) <= MAX_DIFF_CHARS
    pieces = body.split("--- src/")[1:]
    assert len(pieces) >= 30
    assert min(piece.count("P" * 48) for piece in pieces) >= 5
    assert pieces[0].startswith("0000.py")


def test_the_file_list_and_languages_still_cover_every_file():
    """잘려도 파일 이름 목록과 언어 판정은 받은 그대로다. / The name list and languages ignore the budget."""
    patches = [("a.md", _patch("D", 40_000)), ("src/a.go", _patch("P", 40_000)), ("src/b.py", _patch("Q", 100))]
    prompt, languages = build_review_prompt("m", patches)
    assert "a.md\nsrc/a.go\nsrc/b.py" in prompt
    assert set(languages) >= {"go", "python"}


def test_one_very_long_line_is_cut_inside_the_limit():
    """줄바꿈이 없는 파일도 한도 안에서 보인다. / A file without line breaks is still shown, within the limit."""
    text = _diff([("src/a.js", "@@ @@\n+" + "Q" * 50_000)])
    assert 15_000 < text.count("Q") <= MAX_DIFF_CHARS
