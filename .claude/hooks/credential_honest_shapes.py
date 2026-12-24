"""정직한 평평한 Bash 명령의 허락 목록 — credential 훅이 막은 명령을 Bash 가 실제로 돌릴 꼴로 바꿔 다시 판정받게 한다.
An allowlist of honest flat Bash commands: a denied command is rewritten as Bash would run it and judged again.

문법 G(한 줄 · 치환 · 변수 · 중괄호 · 이스케이프 · 리디렉션 없음) 안의 명령만 다룬다(원장 #1963 N06 P2-56 · P2-57 · P2-58).
바꾸는 것은 셋뿐이고 나머지 글자는 그대로다 — (a) 끝 주석을 지운다 · (b) 따옴표 밖 와일드카드 낱말을 실제 항목으로
펼친다 · (c) 이름만 내는 find 의 시험 술어를 지운다. 판정은 늘 원래 훅이 한다(`block_credential_dump.py::def decide_with_hint`).
G 밖이거나 펼치기를 못 믿으면 None — 원래 판정이 그대로 선다.
Only commands in grammar G are handled; the hook judges the rewritten string. None keeps the original verdict.
"""
import importlib.util
import os
import re
import sys

_SAFE_CHARS = frozenset("abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789_./:=,@%+-")
_GLOB_CHARS = frozenset("*?")
_OPERATORS = ("&&", "||", "|", ";")  # 긴 것 먼저 / longest first
_STDERR_TOKENS = ("2>/dev/null", "2>&1")
_DOUBLE_QUOTE_FORBIDDEN = frozenset("$`\\\"")
_CD_WORDS = frozenset({"cd", "pushd", "popd", "chdir"})
# 펼치기 결과를 바꿀 수 있는 셸 설정 · 실행 낱말 — 어느 낱말에든 있으면 펼치지 않는다.
# Words that may change globbing; when any word carries one, nothing is expanded.
_GLOB_OPTION_WORDS = re.compile(r"shopt|GLOBIGNORE|BASHOPTS|^(set|eval|source|\.|exec|builtin|command|enable)$")
# 낱말로 넘겨도 옵션 · 확장이 되지 않는 이름 — 점으로 시작해도 된다(상위집합에 점 이름이 든다).
# Names that stay plain arguments; a leading dot is fine (dot names are part of the superset).
_ENTRY_NAME = re.compile(r"[A-Za-z0-9_.][A-Za-z0-9_.@+,%=-]*")
_MAX_ENTRIES = 64
_MAX_WALK = 20000  # 펼친 폴더 안 링크 검사가 볼 항목 상한 — 넘으면 못 믿는다 / cap for the link walk
# 펼치기보다 앞서거나 같이 도는 명령은 파일을 못 만드는 것만 — 앞 명령이 링크 · 파일을 만들면 실행 때 펼침이 달라진다
# (G 에는 리디렉션이 없다 · Grok A6 — 이 명령들엔 출력 파일 옵션이 없다).
# Commands that run before or alongside an expansion must be unable to create files.
_NON_MUTATING = frozenset({"head", "tail", "wc", "cut", "grep", "ls", "echo", "cat", "tr", "column", "nl", "fold",
                           "true", "pwd"})
# 이름만 내는 find — 이 낱말들과 시험의 값 하나씩만 있으면 내용을 읽거나 쓰거나 실행하지 않는다(Grok A3a · A3b).
# A find made only of these words outputs names and never reads, writes or runs anything.
_FIND_FLAGS = frozenset({"-not", "!", "-a", "-o", "-and", "-or", "-print", "-prune", "-empty", "-quit"})
_FIND_TESTS = frozenset({"-name", "-iname", "-path", "-ipath", "-wholename", "-iwholename", "-regex", "-iregex",
                         "-type", "-maxdepth", "-mindepth"})


# 이 글자가 따옴표 밖 · 큰따옴표 안에서 나오면 따옴표 구조를 이 훑기로 못 믿는다 / constructs requote does not read
_REQUOTE_OUTSIDE = re.compile(r"\\|`|\$[({'\"]|<<|[<>]\(|(?:(?<=[\s;&|()])|^)#")
_REQUOTE_INSIDE = re.compile(r"`|\$[({]")


def requote(command):
    """큰따옴표 안에서 `\\"` 를 쓴 낱말을 같은 뜻의 홑따옴표 꼴로 바꾼 명령 — 바꿀 것이 없거나 뜻이 같다고 못 믿으면 None.
    큰따옴표 안의 백슬래시는 `$` · 백틱 · `"` · 백슬래시 · 줄바꿈 앞에서만 풀린다. 그래서 바꾸는 글자에 `$` · 백틱 · 홑따옴표 ·
    `\\\\` 가 없으면 `\\"` 만 `"` 로 풀고 나머지를 그대로 홑따옴표에 넣은 것이 셸이 넘기는 값과 같다. 한 줄 명령만 본다.
    The same command with double-quoted text that escapes a quote rewritten in single quotes; None when nothing
    changes or the meaning cannot be guaranteed."""
    if "\n" in command or "\r" in command:
        return None
    out, i, changed = [], 0, False
    while i < len(command):
        ch = command[i]
        if ch not in "'\"":
            if _REQUOTE_OUTSIDE.match(command, i):
                return None
            out.append(ch)
            i += 1
            continue
        j = i + 1
        while j < len(command) and command[j] != ch:
            if ch == '"' and _REQUOTE_INSIDE.match(command, j):
                return None
            j += 2 if ch == '"' and command[j] == "\\" else 1
        if j >= len(command):
            return None
        body = command[i + 1:j]
        if ch == '"' and '\\"' in body:
            if any(ch in body for ch in "'$`") or "\\\\" in body:
                return None
            out.append("'" + body.replace('\\"', '"') + "'")
            changed = True
        else:
            out.append(command[i:j + 1])
        i = j + 1
    return "".join(out) if changed else None


class _Word:
    """낱말 — 원문 자리 [start, end) · 글자마다 따옴표 안인지 / a word: its span and per-character quoted flags."""

    def __init__(self, start):
        self.start, self.end, self.chars = start, start, []

    @property
    def value(self):
        """셸이 넘기는 값 / the value the shell passes on."""
        return "".join(ch for ch, _ in self.chars)

    @property
    def unquoted_glob(self):
        """따옴표 밖 와일드카드가 있는가 / does it hold an unquoted wildcard?"""
        return any(ch in _GLOB_CHARS and not quoted for ch, quoted in self.chars)


def _lex(command):
    """G 안이면 (낱말 · 연산자 · 표준 오류 토큰 목록, 주석 시작 자리 또는 None), 밖이면 None.
    주석은 따옴표 밖에서 낱말이 시작되는 자리의 `#` 부터다 — 낱말 중간 · 따옴표 안의 `#` 은 글자다(Bash 와 같다 · Grok A1).
    Tokens and the comment start for a command in G; None otherwise. Only a word-initial `#` outside quotes
    starts a comment, as in Bash."""
    if "\n" in command or "\r" in command:
        return None
    tokens, word, i, n = [], None, 0, len(command)

    def close():
        nonlocal word
        if word is not None:
            word.end = i
            tokens.append(word)
            word = None

    while i < n:
        ch = command[i]
        if ch in " \t":
            close()
            i += 1
            continue
        op = next((o for o in _OPERATORS if command.startswith(o, i)), None)
        if op:
            close()
            tokens.append(op)
            i += len(op)
            continue
        if word is None:
            if ch == "#":
                return tokens, i
            redirect = next((t for t in _STDERR_TOKENS if command.startswith(t, i)), None)
            if redirect:
                after = i + len(redirect)
                if after < n and command[after] not in " \t" and not any(command.startswith(o, after)
                                                                         for o in _OPERATORS):
                    return None
                tokens.append(redirect)
                i = after
                continue
            if ch == "!":
                if i + 1 < n and command[i + 1] not in " \t":
                    return None
                tokens.append(_bang_word(i))
                i += 1
                continue
            word = _Word(i)
        if ch == "'":
            j = command.find("'", i + 1)
            if j < 0:
                return None
            word.chars.extend((c, True) for c in command[i + 1:j])
            i = j + 1
        elif ch == '"':
            j = command.find('"', i + 1)
            if j < 0 or any(c in _DOUBLE_QUOTE_FORBIDDEN for c in command[i + 1:j]):
                return None
            word.chars.extend((c, True) for c in command[i + 1:j])
            i = j + 1
        elif ch in _SAFE_CHARS or ch in _GLOB_CHARS or ch == "#":
            word.chars.append((ch, False))
            i += 1
        else:
            return None
    close()
    return tokens, None


def _bang_word(i):
    """홀로 선 `!` 낱말 / a standalone `!` word."""
    word = _Word(i)
    word.chars.append(("!", False))
    word.end = i + 1
    return word


def _simple_commands(tokens):
    """연산자마다 나눈 단순 명령들 / simple commands split at every operator."""
    commands, current = [], []
    for tok in tokens:
        if tok in _OPERATORS:
            commands.append(current)
            current = []
        else:
            current.append(tok)
    commands.append(current)
    return commands


def _words(simple):
    """단순 명령의 낱말들(표준 오류 토큰 제외) / the words of a simple command."""
    return [t for t in simple if isinstance(t, _Word)]


def _find_edits(simple):
    """이름만 내는 find 의 시험 술어 · 값 자리들 — 허락 목록 밖 낱말 · 값 없는 시험 · 표현식 뒤 경로가 있으면 빈 목록.
    Spans of the expression words of a names-only find; empty when anything falls outside the allowlist."""
    words = _words(simple)
    if not words or words[0].value != "find" or any(q for _, q in words[0].chars):
        return []
    k = 1
    while k < len(words) and not (words[k].value.startswith("-") or words[k].value in ("!", "(")):
        k += 1
    spans = []
    while k < len(words):
        value = words[k].value
        if value in _FIND_FLAGS:
            spans.append((words[k].start, words[k].end))
            k += 1
        elif value in _FIND_TESTS and k + 1 < len(words):
            spans.append((words[k].start, words[k].end))
            spans.append((words[k + 1].start, words[k + 1].end))
            k += 2
        else:
            return []
    return spans


def _segment_regex(segment):
    """와일드카드 마디의 정규식(대소문자 무시 — 상위집합) / the case-insensitive regex of a glob segment."""
    body = "".join("[^/]*" if ch == "*" else "[^/]" if ch == "?" else re.escape(ch) for ch in segment)
    return re.compile(body, re.IGNORECASE)


def _is_link(path):
    """링크 · 정션인가 — 이름과 다른 곳을 연다 / a symlink or junction opens somewhere other than its name."""
    return os.path.islink(path) or getattr(os.path, "isjunction", lambda _p: False)(path)


def _expand(base, pattern):
    """와일드카드를 Bash 가 고를 수 있는 모든 항목의 상위집합으로 펼친다 — 점 이름 · 대소문자만 다른 이름까지 넣어, 환경에서
    물려받은 dotglob · nocaseglob 이 켜져 있어도 빠지는 항목이 없다(Grok A5). 다룰 수 없는 꼴 · 링크 · 정션 · 끝 점 마디면 None.
    A superset of every entry Bash could pick, dot names and case variants included; None for shapes it does
    not handle, links, junctions and trailing-dot parts (Win32 drops the dot and opens another name)."""
    if pattern.startswith("/") or ":" in pattern or "**" in pattern:
        return None
    trailing = pattern.endswith("/")
    segments = pattern.rstrip("/").split("/")
    # `..` 는 논리 경로(Bash cd)와 물리 경로가 갈릴 수 있다 — 끝 점 마디와 함께 거부한다(Grok 3edd07e7).
    # `..` may resolve logically in Bash and physically on disk; refuse it with the other trailing-dot parts.
    if any(not seg or (seg.endswith(".") and seg != ".") for seg in segments):
        return None
    paths = [""]
    for k, seg in enumerate(segments):
        last = k == len(segments) - 1
        want_dir = not last or trailing
        if not any(ch in _GLOB_CHARS for ch in seg):
            exists = os.path.isdir if want_dir else os.path.lexists
            found = [p + seg for p in paths if exists(os.path.join(base, p + seg))]
        else:
            if seg.startswith("."):
                return None
            found = _matching_entries(base, paths, _segment_regex(seg), want_dir)
            if found is None:
                return None
        if any(_is_link(os.path.join(base, p)) for p in found):
            return None
        paths = found if last else [p + "/" for p in found]
        if len(paths) > _MAX_ENTRIES:
            return None
    # 항목 검사는 `grep -r`(안쪽 링크를 따라가지 않음)로 잰다 — 원래 명령이 `-R` 이어도 같은 것을 읽게, 펼친 폴더 안
    # 어디든 링크가 있으면 거부한다(Grok 3edd07e7). / The entry check uses `grep -r`; refuse any link inside an entry.
    if any(_holds_link(os.path.join(base, p)) for p in paths):
        return None
    if trailing:
        paths = [p if p.endswith("/") else p + "/" for p in paths]
    return paths


def _holds_link(path):
    """폴더 안 어디든 링크 · 정션이 있는가 — 못 다 재면(오류 · 상한 초과) 참 / any link inside; true when unsure."""
    if not os.path.isdir(path):
        return False
    failed, seen = [], 0
    for root, dirs, files in os.walk(path, onerror=failed.append):
        for name in dirs + files:
            seen += 1
            if seen > _MAX_WALK or _is_link(os.path.join(root, name)):
                return True
    return bool(failed)


def _matching_entries(base, parents, regex, want_dir):
    """부모 폴더마다 정규식에 맞는 항목 — 안전 이름 밖 · 끝 점 이름이 끼거나 목록을 못 읽으면 None.
    Entries matching the regex under each parent; None when a name outside the safe set matches or a listing fails."""
    found = []
    for parent in parents:
        try:
            names = sorted(os.listdir(os.path.join(base, parent) if parent else base))
        except OSError:
            return None  # 못 읽은 폴더를 건너뛰면 부분 결과를 전체로 믿는다 / a partial listing is not the match set
        for name in names:
            if not regex.fullmatch(name):
                continue
            if not _ENTRY_NAME.fullmatch(name) or name.endswith("."):
                return None
            if want_dir and not os.path.isdir(os.path.join(base, parent + name)):
                continue
            found.append(parent + name)
    return found


def rewrite(command, cwd, to_native, entry_is_safe):
    """G 안이면 바꾼 명령(바꿀 것이 없으면 원문 그대로), G 밖이거나 펼치기를 못 믿으면 None.
    `to_native(path)` 는 Git Bash 경로가 여는 이 OS 경로(None = 모름), `entry_is_safe(base, rel)` 는 그 항목 전체를
    읽어도 되는지를 원래 훅의 판정으로 답한다 — 펼친 항목이 모두 그 자체로 안전하므로 순서 · 역할이 달라도 읽는 것은
    승인된 항목뿐이다(Grok A7).
    The rewritten command for G (unchanged when nothing applies); None otherwise. Every expanded entry is safe on
    its own, so order or role (pattern, count, option value) cannot make Bash read an unchecked path."""
    lexed = _lex(command)
    if lexed is None:
        return None
    tokens, comment_at = lexed
    commands = _simple_commands(tokens)
    # 빈 명령(`;;` · `a && && b` · 끝 `|`)은 Bash 문법 오류다 — 맨 끝 `;` 뒤만 허락한다(Grok A2).
    # Empty commands are syntax errors; only a trailing `;` may leave one.
    trailing_empty = len(commands) > 1 and not _words(commands[-1]) and tokens[-1] != ";"
    if any(not _words(s) for s in commands[:-1]) or trailing_empty:
        return None
    edits = []  # (start, end, replacement)
    if comment_at is not None:
        edits.append((comment_at, len(command), ""))
    for simple in commands:
        edits.extend((start, end, "") for start, end in _find_edits(simple))
    glob_words = [w for simple in commands for w in _words(simple) if w.unquoted_glob]
    if glob_words:
        expanded = _expand_words(tokens, commands, glob_words, cwd, to_native, entry_is_safe)
        if expanded is None:
            return None
        edits.extend(expanded)
    # 두 편집이 같은 낱말을 고치면(find 값 자리의 따옴표 밖 와일드카드) 바꾼 글자가 Bash 가 돌릴 꼴이 아니다.
    # Two edits on one word (an unquoted glob as a find value) would not yield what Bash runs.
    spans = sorted((start, end) for start, end, _ in edits)
    if any(later[0] < earlier[1] for earlier, later in zip(spans, spans[1:])):
        return None
    out = command
    for start, end, text in sorted(edits, reverse=True):
        out = out[:start] + text + out[end:]
    return out


def _expand_words(tokens, commands, glob_words, cwd, to_native, entry_is_safe):
    """와일드카드 낱말들의 바꿀 자리 — 기준 폴더 · 셸 설정 · 앞서 도는 명령 · 항목 안전을 못 믿으면 None.
    Replacement spans for the glob words; None when the base, options, earlier commands or entries are not trusted."""
    first_op = next((t for t in tokens if t in _OPERATORS), None)
    base = _expansion_base(commands, first_op, cwd, to_native)
    if base is None or any(_GLOB_OPTION_WORDS.search(w.value) for s in commands for w in _words(s)):
        return None
    if not _nothing_mutates_before_expansion(tokens, commands):
        return None
    edits = []
    for word in glob_words:
        if any(quoted for _, quoted in word.chars) or "=" in word.value:
            return None
        found = _expand(base, word.value)
        if found is None:
            return None
        if not found:
            continue  # 맞는 것이 없으면 Bash 도 글자 그대로 넘긴다 / no match: Bash passes the word as written
        if not all(entry_is_safe(base, rel) for rel in found):
            return None
        edits.append((word.start, word.end, " ".join(f"'{rel}'" for rel in found)))
    return edits


def _expansion_base(commands, first_op, cwd, to_native):
    """펼칠 기준 폴더 — 맨 앞 `cd <글자> &&` 하나면 그 폴더(실패하면 뒤가 안 돈다), 그 밖의 cd 류가 있으면 None.
    The folder globs expand in: the target of a single leading literal `cd <dir> &&`, else the hook cwd."""
    if any(w.value in _CD_WORDS for s in commands for w in _words(s)[1:]):
        return None
    cd_at = [k for k, s in enumerate(commands) if _words(s) and _words(s)[0].value in _CD_WORDS]
    if not cd_at:
        return cwd
    if cd_at != [0] or first_op != "&&":
        return None
    words = _words(commands[0])
    if len(words) != 2 or len(commands[0]) != 2 or words[1].unquoted_glob or words[1].value.startswith("-"):
        return None
    if ".." in words[1].value.split("/"):
        return None  # Bash cd 는 `..` 를 논리로, 파일 시스템은 물리로 푼다 / logical cd vs physical path (Grok 3edd07e7)
    native = to_native(words[1].value)
    if native is None:
        return None
    target = native if os.path.isabs(native) else os.path.join(cwd, native)
    return target if os.path.isdir(target) else None


def _nothing_mutates_before_expansion(tokens, commands):
    """마지막으로 펼치는 명령이 든 파이프라인 끝까지의 단순 명령이 모두 파일을 못 만드는가(맨 앞 cd 제외).
    Are all simple commands up to the end of the last expanding pipeline unable to create files?"""
    ops = [t for t in tokens if t in _OPERATORS]
    end = max(k for k, s in enumerate(commands) if any(w.unquoted_glob for w in _words(s)))
    while end < len(ops) and ops[end] == "|":
        end += 1
    for k in range(end + 1):
        words = _words(commands[k])
        if not words or (k == 0 and words[0].value in _CD_WORDS):
            continue
        name = words[0].value
        if name == "find" and (_find_edits(commands[k]) or _only_starts(words)):
            continue
        if name not in _NON_MUTATING:
            return False
    return True


def _only_starts(words):
    """find 가 시작 경로만 받았는가 / a find with start paths only."""
    return all(not (w.value.startswith("-") or w.value in ("!", "(")) for w in words[1:])


def _make_stdout_safe() -> None:
    """Windows cp949 stdout 크래시 방지 — 관용구 복제(정책 16 최소 추상화) / UTF-8 stdout on cp949 consoles."""
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except (AttributeError, ValueError):
        pass  # 캡처된 stream 등 reconfigure 미지원 — 무시 / stream without reconfigure


def main(argv: list[str]) -> int:
    """`py -3 .claude/hooks/credential_honest_shapes.py '<명령>' [작업 폴더]` — 원래 판정 · 바꾼 꼴 · 최종 판정을 보여 준다
    (오탐을 조사할 때). 명령은 홑따옴표로 감싸 넘긴다. / Show the original verdict, the rewrite and the final verdict."""
    _make_stdout_safe()
    if not argv:
        print("사용법: credential_honest_shapes.py '<명령>' [작업 폴더]")
        return 2
    # 훅이 이 모듈을 import 하므로 여기서는 파일 경로로 적재한다 — import 문으로 부르면 고리가 생긴다(CodeQL py/cyclic-import).
    # The hook imports this module, so load it from its file path instead of an import statement (no cycle).
    folder = os.path.dirname(os.path.abspath(__file__))
    sys.path.insert(0, folder)
    spec = importlib.util.spec_from_file_location("block_credential_dump_cli",
                                                  os.path.join(folder, "block_credential_dump.py"))
    hook = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(hook)
    command, cwd = argv[0], os.path.abspath(argv[1] if len(argv) > 1 else os.getcwd())
    before = hook._decide_as_written(command, cwd, "bash")  # pylint: disable=protected-access
    plain = requote(command)
    flat = rewrite(plain or command, cwd, hook._bash_native, hook._entry_is_safe) or plain  # pylint: disable=protected-access
    print(f"원래 판정: {before[0] if before else '통과'}")
    print(f"바꾼 꼴: {flat if flat is not None else '없음(문법 밖이거나 펼치기를 못 믿음)'}")
    final = hook.decide_with_hint(command, cwd, "bash")
    print(f"최종 판정: {final[0] if final else '통과'}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
