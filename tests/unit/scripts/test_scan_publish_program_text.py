"""프로그램 글 속의 gh 호출 — 실행할 수 있는 식이면 못 잰 것으로 막고, 글을 찾고 바꾸는 식은 통과한다.
gh calls inside another command's program text: denied when the text can run them, allowed when it only matches or edits."""
import time

import pytest

import scripts.scan_publish as scan
from tests.unit.scripts.test_scan_publish import _denied, _hook
from tests.unit.scripts.test_scan_publish_fail_closed import work  # noqa: F401  # pylint: disable=unused-import

_CALL = "gh gist create x"
_RUNS_IT = [
    f"gh pr view 1 | sed 's/.*/{_CALL}/e'",
    f"gh pr create --help | sed 's/.*/{_CALL}/e'",
    f"echo a | sed 's/.*/{_CALL}/e'",
    f"echo a | sed -e 's/.*/{_CALL}/ge'",
    f"echo a | sed -E 's=.*={_CALL}=Ie; p'",
    f"echo a | LC_ALL=C sed \"s/.*/{_CALL}/e\"",
    f"echo a | sed 's/a\\/b/x/; s/x/{_CALL}/e'",
    f"echo a | sed 's_.*_{_CALL}_e'",
    f"echo a | sed 'sQ.*Q{_CALL}Qe'",
    f"echo a | sed 's/a[/]b/{_CALL}/ e'",
    f"echo a | sed 's/.*/{_CALL}/w out.txt\ns/x/y/e'",
    f"echo a | sed -e 's/.*/{_CALL}/' -e 'e'",
    f"echo a | sed -n --expression='s/.*/{_CALL}/;e'",
    f"echo a | sed -Ee 's/.*/{_CALL}/;$!e'",
    f"echo a | sed ':z;/x/bz;\\,a,Ie ./{_CALL}'",
    f"echo a | sed 's/.*/{_CALL}/;k'",
    f"echo a | sed '# x\\\ne ./{_CALL}'",
    f"echo a | sed ':x;t x s/.*/{_CALL}/e'",
    f"echo a | sed ':a;t a s/.*/{_CALL}/e'",
    f"echo a | sed ': x s/.*/{_CALL}/e'",
    f"echo a | awk '{{ print | \"/usr/bin/{_CALL}\" }}'",
    f"perl -e 'open(P, \"/usr/bin/{_CALL}|\")'",
    f"perl -e 'exec \"/usr/bin/{_CALL}\"'",
    f"echo a | sed 'r x\\\ne ./{_CALL}'",
    f"echo a | sed '1e /usr/bin/{_CALL}'",
    f"echo a | sed '/a/e ./{_CALL}'",
    f"echo a | perl -ne 'print qx/{_CALL}/'",
    f"gh pr view 1 | perl -pe 's/x/`x`/; system q/{_CALL}/'",
    f"ruby -e 'puts %x/{_CALL}/'",
]
_ONLY_TEXT = [
    "sed -n '/gh pr create/p' notes.txt",
    "sed -n '/gh pr create/,$p' notes.txt",
    "sed -e 's/gh pr view/done/g' notes.txt",
    "sed 's/gh pr view/see/' notes.txt",
    "sed 's/gh pr view/item 1e extra/' notes.txt",
    "sed 's/gh pr view/a;e b/' e.txt",
    "sed '/gh pr view/a 1;e text' notes.txt",
    "sed '/gh pr view/d # e x' notes.txt",
    "sed 's/gh pr view/x/w e.txt' notes.txt",
    "sed '/gh pr view/Id' notes.txt",
    "sed -n -e '/gh pr view/{p;q5}' -e '2,4!p' e",
    "sed -ie '/gh pr view/d' notes.txt",
    'm=9; sed -n "/gh pr view/,${m}p" notes.txt',
    'sed -n "/gh pr view/,$m p" notes.txt',
    "perl -pe 's/gh pr view/done/' notes.txt",
    "perl -pe 's/gh pr view/a|b/' notes.txt",
    "perl -pe 's/gh pr view/open/' notes.txt",
    "awk '/gh pr view|item/ {print $1}' notes.txt",
    "gh pr view 1 | sed 's/^/  /'",
    "gh pr view 1 | sed -n '1,20p'",
    "ls ~/.config/gh && perl -v",
    "perl -ne 'print if /error/' ~/.config/gh/notes.txt",
]


@pytest.mark.parametrize("command", _RUNS_IT)
def test_program_text_that_can_run_gh_is_denied(command, work, monkeypatch, capsys):  # noqa: F811  # pylint: disable=redefined-outer-name
    assert _denied(_hook(monkeypatch, capsys, command, work)), command
    _counts, unread = scan.judge_command(command, str(work), "bash")
    assert any(note.startswith("(알아보지 못한 꼴로 부른 gh") for note in unread), command


@pytest.mark.parametrize("command", _ONLY_TEXT)
def test_program_text_that_only_matches_or_edits_passes(command, work, monkeypatch, capsys):  # noqa: F811  # pylint: disable=redefined-outer-name
    assert not _denied(_hook(monkeypatch, capsys, command, work)), command


@pytest.mark.parametrize("filler", ["s/a\\\\", "s/", "s/a/b/;", "s=\\=", "p;", "[", "[[:", "[]", "/[a]/,", "$1", "${"])
def test_long_program_text_is_judged_quickly(filler, work, monkeypatch, capsys):  # noqa: F811  # pylint: disable=redefined-outer-name
    began = time.perf_counter()
    _hook(monkeypatch, capsys, f"echo a | sed '{filler * 2000} /{_CALL}'", work)
    assert time.perf_counter() - began < 5, filler
