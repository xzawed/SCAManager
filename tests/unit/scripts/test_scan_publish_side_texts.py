"""게시 전 검사 — 본문 · 제목이 아닌 플래그로 게시되는 글(닫는 댓글 · 설명) ([WBS] #2119 P2-109).
Publish scan: text published through flags other than body and title (closing comments, descriptions).
"""
import pytest

from tests.unit.scripts.test_scan_publish import _denied, _hook

_TOKEN = "gh" + "p_" + "A1b2C3d4E5f6G7h8I9j0K1l2M3n4O5p6"
_SIDE_TEXTS = [
    ("issue close 1", "-c", "--comment"), ("issue reopen 1", "-c", "--comment"),
    ("pr close 1", "-c", "--comment"), ("pr reopen 1", "-c", "--comment"), ("pr close 1", "-dc", "--comment"),
    # 값이 없는 플래그와 묶은 꼴 / clustered behind a valueless flag
    ("pr close 1", "-ddc", "--comment"), ("repo create r --public", "-cd", "--description"), ("repo new r --public", "-ch", "--homepage"),
    ("label create l", "-fd", "--description"),
    ("repo create r --public", "-d", "--description"), ("repo new r --public", "-h", "--homepage"),
    ("repo edit", "-d", "--description"), ("repo edit", "-h", "--homepage"),
    ("label create l", "-d", "--description"), ("label edit l", "-d", "--description"), ("label edit l", "-n", "--name"),
    ("project edit 1", "-d", "--description"), ("project edit 1", None, "--readme"),
    ("project item-edit", None, "--text"), ("project field-create 1", None, "--name"),
    ("project field-create 1", None, "--single-select-options"),
]
_CASES = [f"gh {sub} {flag}" for sub, short, long in _SIDE_TEXTS for flag in ([short] if short else []) + [f"{long}="]]


@pytest.fixture
def work(tmp_path):
    (tmp_path / "leak.md").write_text(_TOKEN + "\n", encoding="utf-8")
    return tmp_path


@pytest.mark.parametrize("value", [_TOKEN, '"$(cat leak.md)"', '"`cat leak.md`"', '"$X"', '"done: $(cat leak.md)"', '"c $(cat leak.md)"'],
                         ids=["token", "substitution", "backticks", "variable", "inner", "c-word"])
@pytest.mark.parametrize("call", _CASES)
def test_side_texts_are_measured_when_glued_to_the_flag(call, value, work, monkeypatch, capsys):
    """🔴 플래그에 바로 붙여 써도 게시되는 글이다 — 띄어 쓴 꼴과 똑같이 잰다."""
    assert _denied(_hook(monkeypatch, capsys, call + value, work)), call + value


@pytest.mark.parametrize("value", [_TOKEN, '"$(cat leak.md)"', '"$X"'], ids=["token", "substitution", "variable"])
@pytest.mark.parametrize("call", [case for case in _CASES if not case.endswith("=")])
def test_side_texts_written_apart_are_still_denied(call, value, work, monkeypatch, capsys):
    assert _denied(_hook(monkeypatch, capsys, f"{call} {value}", work)), call


@pytest.mark.parametrize("command", [
    "gh issue close 1 -c", "gh pr close 1 --comment", 'gh issue close 1 -c "see /home/' + 'someone/notes"',
])
def test_a_missing_value_or_a_home_path_in_a_side_text_is_denied(command, work, monkeypatch, capsys):
    """값이 빠졌거나, 게시되는 글에 개인 홈 경로가 있으면 막는다 / a missing value, or a personal home path."""
    assert _denied(_hook(monkeypatch, capsys, command, work)), command


@pytest.mark.parametrize("command", [
    'gh issue close 1 -c "done in #2"', 'gh issue close 1 -c"done in #2"', "gh issue close 1 --comment='done' -r completed",
    'N=3; gh issue close 1 --comment="see #$N"', 'gh pr close 1 -d -c "superseded"', 'gh pr close 1 -dc "superseded"',
    'gh pr review 1 --comment -b "looks fine"', 'gh pr review 1 -c -b "looks fine"', "gh pr create -d -t t -b b", "gh pr close 1 -d",
    'gh repo edit -d"a tool" --homepage=https://example.com', 'gh label create bug -c ff0000 -d "broken"', "gh label create bug -cff0000",
    'gh label create bug -fc ff0000 -d "broken"', 'gh label create bug -fd"broken"', 'gh repo create r --public -cd "a tool"', "gh pr close 1 -- -dc",
    'gh repo clone o/r -- -c core.autocrlf=false', "gh issue view 1 -c", 'gh project item-edit --id I --text="ok"',
])
def test_ordinary_side_texts_still_pass(command, work, monkeypatch, capsys):
    assert not _denied(_hook(monkeypatch, capsys, command, work)), command
