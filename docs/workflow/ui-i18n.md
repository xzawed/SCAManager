## 지형

페이지 = `src/ui/routes/<도메인>.py` → `TemplateResponse(request, "<x>.html", {..., "locale": get_locale(request)})`. `src/ui/router.py` 에서 `/repos/{name}`(catch-all)은 마지막. `landing.html` 만 독립 head, 나머지는 `base.html` 상속. 브라우저 화면 요청의 404·403·5xx 는 `src/ui/error_page.py` 가 `error.html` 로 그린다(`/api/…`·`Accept: */*` 는 기본 응답). 화면이 그대로 남는 실패(폼 전송 · 연결 끊김)는 `src/templates/base.html::id="stayNotice"` 가 알린다.
CSS 순서 = `src/templates/base.html::css/tokens.css">` 부터의 `<link>` 순서.

## 설정 토글을 추가한다

체크박스 마크업만 넣으면 **저장되지 않고, 어떤 가드도 잡지 않는다**
(`check_config_5way_sync.py` 는 `settings.html` 을 범위 밖에 둔다). 5곳을 같은 PR 에 넣는다.

1. `src/models/repo_config.py` — `Column(Boolean, default=False, nullable=False)` + 마이그레이션([db.md](db.md))
2. `src/config_manager/manager.py::class RepoConfigData` — 같은 이름 필드. 빠지면 저장할 때마다 기본값으로 덮인다
3. `src/api/repos.py` `RepoConfigUpdate` — 같은 이름 필드. 1~3 불일치는 pre-commit `check-config-5way-sync` 가 red
4. `src/ui/routes/settings.py::def build_repo_config_from_form` `upsert_repo_config(db, RepoConfigData(` 에 `<name>=form.get("<name>") == "on",`
5. `src/templates/settings.html` `.toggle-row` 복제 (`{% if config.<name> %}checked{% endif %}`).
   프리셋 3버튼이 그 토글을 함께 바꿔야 하면 `src/templates/settings.html::var PRESETS` 3블록과
   `src/templates/settings.html::function applyPreset` 안의 적용 지점에도 넣는다 — 독립 토글이면 불필요하다.
   단순 모드에 노출하려면 `src/ui/routes/settings.py::_SIMPLE_MODE_FIELDS =` 에 등재한다 —
   미등재 필드가 기본값과 다르면 화면이 고급 모드로 열린다.

문구 키: 제목·설명은 `settings_page.<섹션>.<name>_title/_desc`, 프리셋 diff 라벨만 `settings.field_<name>` — `_KEYS` 대상은 후자뿐이다.

## 문구

1. `src/i18n/translations/` `en/ko/ja.json` 3개 동시 — 키 집합 불일치 = `tests/unit/i18n/test_loader.py::def test_all_locales_have_identical_key_sets` red.
2. 템플릿 = `{{ 'ns.key' | i18n_args(locale | default('ko')) }}`(생략형 금지). 변수는 kwarg — `| safe` 엔 사용자 입력 금지(미이스케이프).
3. `settings.*` 키는 `tests/unit/test_i18n_settings.py::_KEYS =` 도 = 템플릿 참조와 set 동등. Python 은 `get_text("ns.key", locale)`.

## 화면

1. 색·간격·반경 = `var(--...)`. 새 토큰은 `src/static/css/tokens.css` `[data-theme]` 4블록 전부.
2. 스타일: `components.css`(공용) · `pages.css` · `admin.css`(관리자) · `repo_insights.css`.
3. 인라인 `<script>` top-level 은 `var`, 리스너는 named handler + `removeEventListener`/`AbortController`(hx-boost swap 이 재실행).
   첫 그림에 보일 상태(테마·등장 전)는 body 끝이 아니라 `base.html` `<head>` 부트스트랩이 정한다 — 등장 대상을 늘리면 `html.fx-pending` 목록도(`tests/unit/ui/test_first_paint_bootstrap.py`).
4. `new Chart` 앞 `if (typeof Chart === 'undefined') return;`.
5. `input`/`select` = i18n `aria-label`, `.field-label` = `for`.
6. 외부 CDN 금지(CSP `src/main.py::Content-Security-Policy` = `'self'`) — `src/static/vendor/` 참조.
7. Tailwind 유틸 신규 시 `npm run build`. `dist/tailwind.css` = gitignore(커밋 금지).
8. 표 행(`tr`·행에 단 클래스)엔 ::before·::after 금지 — 강조선은 `td:first-child::before`(`tests/unit/ui/test_table_row_pseudo_element.py::def test_no_table_row`).
9. hover 로 면을 바꾸면 행 = `--table-row-hover` · 카드 = `--bg-card-hover`(칩 면 `--bg-mute`·`--bg-card-hi` 금지 — `tests/unit/ui/test_hover_surface_contrast.py::def test_rows_and_cards_repaint_hover_with_the_hover_tokens`).
10. 누르는 것은 `button`·`a[href]` 로 — `onclick` 만 단 `tr`·`th` 는 Tab 이 못 닿는다. 메뉴 키 계약 = `src/templates/base.html::function _wireMenuKeys`.
11. CSS 중첩(규칙 안 규칙)은 쓰지 않는다 — `tests/unit/ui/test_css_structure.py` 가 결함으로 본다. Chromium 이 원문 규칙을 다 갖는지는 `e2e/test_stylesheet_integrity.py`.
12. 화면 폭 · 줄바꿈 판정은 CI 글꼴로 한다 — 웹 글꼴 없이 `system-ui` 로 그려 기기마다 글꼴이 다르다. 폭 시험은 렌더러가 말한 글꼴을 읽어 CI 에서 판정 글꼴(`e2e/test_history_table_phone.py::_JUDGING_LATIN_FONT =`)인지 확인한다. 폰 글꼴은 안드로이드 꼴만 쟀고 iOS 는 못 잰다 — 폭 목록은 여유를 남긴다.
13. 대비 · 크기 계약 — 글자 대비 AA(4.5 : 1 · 큰 글자 3 : 1) · 누르는 것 24 px 이상(`e2e/test_theme_mobile_guards.py::def test_every_control_meets_the_24px_target_on_mobile(`) · 칠한 면의 바탕 · 테두리 · 글자 토큰은 «잠긴 3종 세트» 로 함께 고르고 면을 만든 토큰을 글자로 쓰지 않는다(`tests/unit/ui/test_self_tint_text_idiom.py`) · 쓰지 않는 토큰을 남기지 않는다(`tests/unit/ui/test_no_dead_design_tokens.py`). 대비는 `tests/unit/ui/_contrast.py` 로 재는 시험들이 지킨다.
14. CSS 를 고치기 전에 그 규칙이 렌더된 요소에 실제로 적용되는지(계산된 스타일)부터 잰다 — 닿지 않는 규칙은 고치지도 핀으로 잡지도 않는다.

## 검증

```
py -3 -m pytest tests/unit/ui tests/unit/i18n tests/unit/templates
py -3 -m pytest e2e/ -p no:asyncio
uvicorn src.main:app --reload --port 8000
```

4테마 × 모바일/데스크탑 확인. 테마 = 헤더 드롭다운 → `localStorage['sca-theme']`.
언어 = `POST /api/users/me/preferred-language` → DB + Cookie `preferred_language`(httponly) → `LocaleMiddleware`. 없으면 `Accept-Language` → `DEFAULT_LOCALE`(`en`).
