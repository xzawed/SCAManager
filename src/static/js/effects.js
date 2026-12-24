/* ============================================================================
   SCAManager · Effects controller
   ----------------------------------------------------------------------------
   - Stagger entry animations via IntersectionObserver
   - Count-up animation for KPI numbers
   - Score-bar / frequency-bar grow-in
   - SVG chart line draw + donut segment grow
   - Smooth in-page scroll
   All effects respect [data-motion="still"] and prefers-reduced-motion.

   hx-boost 재실행: init() 은 최초 로드 1회 + htmx:afterSettle / htmx:historyRestore
   마다 재실행 (remove-before-add 단일 슬롯 document._fxEffectsHandler). body swap 후
   애니메이션이 재생되지 않던 고착(opacity:0 / 0%)을 봉인한다 (U2). 부분 swap 재애니메이션은
   `seen` WeakMap(노드→effect 태그 집합) 멱등 가드로 차단 — 각 setup 은 헬퍼 `freshOnly(nodeList,
   tag)` 로 해당 effect 태그가 미처리한 노드만 조회·등록해 반환한다. effect 마다 독립적으로 새로
   삽입된 DOM 노드만 처리하고 잔존 노드는 건너뛴다(한 노드를 여러 effect 가 대상으로 삼아도 각 1회).
   hx-boost re-run: init() runs once on first load + on every htmx:afterSettle /
   htmx:historyRestore (single-slot remove-before-add via document._fxEffectsHandler),
   fixing the post-body-swap animation freeze (U2). Each setup uses the helper `freshOnly(nodeList,
   tag)` to fetch, register, and return only the nodes this effect tag has not yet processed, so the `seen`
   WeakMap (node → set of effect tags) keeps re-runs idempotent per-effect — only freshly inserted
   DOM nodes are processed and surviving nodes are skipped (a node targeted by multiple effects is
   handled once by EACH).
   ========================================================================== */
(function () {
  "use strict";

  const reduced = () =>
    document.documentElement.getAttribute("data-motion") === "still" ||
    matchMedia("(prefers-reduced-motion: reduce)").matches;

  // 노드별 처리 완료 effect 태그 집합 — 재실행 멱등 가드. 새 DOM 노드(swap)는 미포함 → 처리됨.
  // effect 마다 독립 태그로 추적 — 한 노드를 여러 effect 가 대상으로 삼아도(예: .repo-card 는
  // entry + magnetic 양쪽) 각 effect 가 독립적으로 1회만 처리한다 (공유 집합 충돌 방지).
  // Per-node set of completed effect tags — re-run idempotency guard. New DOM nodes (swap) are
  // absent → processed. Tracked per-effect so a node targeted by multiple effects (e.g. .repo-card
  // by both entry + magnetic) is processed exactly once by EACH effect (no shared-set collision).
  const seen = new WeakMap();

  // 안전망(onceInView) 누적 방지: init() 에서 일괄 dispose 하지 않는다. effects.js 는 <body> 외부
  // 스크립트라 hx-boost swap 마다 IIFE 가 재실행(즉시 init) + htmx:afterSettle 로 init 이 한 번 더
  // 호출된다(nav 당 2~3회). init 첫 줄에서 직전 안전망을 일괄 dispose 하면, 같은 closure 의
  // freshOnly(seen) 이 이미 처리한 노드를 EMPTY 로 반환해 재등록을 막아 → count-up 이 observer·리스너
  // 없이 "0" pre-fill 에 영구 고착됐다. 게다가 _disposers 는 IIFE 재실행마다 fresh 라
  // 이전 nav 의 누수도 못 잡았다. 대신 scroll/resize 리스너는 sweep 의 `!el.isConnected` 검사가
  // 자가 정리한다(다음 scroll/resize 때 detached 노드를 pending 에서 제거 → 비면 리스너 해제).
  // No blanket dispose in init(): effects.js is an external <body> script, so the IIFE re-executes on
  // every hx-boost swap (immediate init) AND htmx:afterSettle fires init again (2-3x per nav). Tearing
  // down the prior safety net at init start left count-up nodes with no observer/listener — the same
  // closure's freshOnly(seen) returns EMPTY for already-seen nodes, blocking re-registration → "0"
  // pre-fill sticks forever. Instead, sweep's `!el.isConnected` check self-cleans
  // the scroll/resize listeners (detached nodes are dropped from pending → listeners released when empty).

  // 해당 effect(tag)가 아직 처리하지 않은 노드만 반환 + 처리 표시 (중복 애니메이션/리스너 방지).
  // Return only nodes this effect (tag) has not yet processed + mark them (no duplicate anim/listener).
  function freshOnly(nodeList, tag) {
    const out = [];
    nodeList.forEach((el) => {
      let tags = seen.get(el);
      if (!tags) {
        tags = new Set();
        seen.set(el, tags);
      }
      if (tags.has(tag)) return;
      tags.add(tag);
      out.push(el);
    });
    return out;
  }

  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", init);
  } else {
    init();
  }

  // hx-boost body swap / 뒤로가기 복원 후 재초기화 — remove-before-add 단일 슬롯 패턴.
  // Re-initialize after hx-boost body swap / back-nav restore — remove-before-add single slot.
  if (document._fxEffectsHandler) {
    document.removeEventListener("htmx:afterSettle", document._fxEffectsHandler);
    document.removeEventListener("htmx:historyRestore", document._fxEffectsHandler);
  }
  document._fxEffectsHandler = init;
  document.addEventListener("htmx:afterSettle", document._fxEffectsHandler);
  document.addEventListener("htmx:historyRestore", document._fxEffectsHandler);

  // 떠나는 화면을 htmx 가 이동 기록에 저장하기 직전에 숫자 · 막대를 서버 값으로 되돌린다 — 안 하면 «뒤로» 왔을 때
  // «0» 이나 세던 도중의 값이 그대로 굳는다. 값은 DOM 속성에서 읽는다(어느 클로저가 바인딩했든 되돌린다). 바인딩 표시는
  // 남겨, 돌아온 화면은 다시 세지 않고 떠날 때의 끝값을 보인다.
  // Right before htmx stores the outgoing page, put numbers and bars back to the server's values; otherwise Back shows
  // a frozen "0" or a mid-count value. The bound marks stay, so the restored page does not count again.
  if (document._fxSettleHandler) {
    document.removeEventListener("htmx:beforeHistorySave", document._fxSettleHandler);
  }
  document._fxSettleHandler = settleForHistory;
  document.addEventListener("htmx:beforeHistorySave", document._fxSettleHandler);

  function settleForHistory() {
    document.querySelectorAll("[data-cu-final]").forEach((el) => {
      const node = numericTextNode(el);
      if (node) node.nodeValue = el.dataset.cuFinal;
    });
    document.querySelectorAll(".score-bar[data-sb-pct]").forEach((bar) => {
      bar.style.setProperty("--sb-pct", bar.dataset.sbPct);
    });
    document.querySelectorAll(".freq-row__bar-fill[data-target-width]").forEach((fill) => {
      fill.style.width = fill.dataset.targetWidth;
    });
  }

  /* ----- shared IntersectionObserver factory ------------------------------ */
  function onceInView(elements, callback, opts = { threshold: 0.15, rootMargin: "0px 0px -60px 0px" }) {
    if (!("IntersectionObserver" in window)) {
      elements.forEach((el) => callback(el));
      return;
    }
    // fired 가드 — IO 콜백과 아래 안전망의 중복 실행 방지(요소당 1회). pending = 아직 실행 안 된 요소.
    // fired guard prevents double-run between IO callback and safety net; pending = not-yet-fired set.
    const fired = new WeakSet();
    const pending = new Set(elements);
    const fire = (el) => {
      if (fired.has(el)) return;
      fired.add(el);
      pending.delete(el);
      callback(el);
    };
    const io = new IntersectionObserver((entries) => {
      entries.forEach((e) => {
        if (e.isIntersecting) {
          fire(e.target);
          io.unobserve(e.target);
        }
      });
    }, opts);
    elements.forEach((el) => io.observe(el));
    // 🔴 안전망: hx-boost body swap race / IntersectionObserver 콜백 영구 미발동 시 "0" 으로
    // pre-fill 된 count-up 숫자(점수 등)가 고착된다(운영 사고 2026-06-18). 화면 안의 미실행 요소를
    // 강제 실행하되 one-shot 이 아니라 scroll/resize 에도 지속 sweep — 처음엔 화면 밖이던 아래쪽
    // repo 카드/차트/카운터가 스크롤로 보일 때도 복구한다. pending 이 비면 리스너 해제.
    // Safety net: if the IO callback never fires (hx-boost swap race / permanent miss), the
    // "0"-prefilled count-up sticks. Force-run in-viewport elements, and keep sweeping on
    // scroll/resize (not one-shot) so below-fold elements recover when scrolled into view.
    const sweep = () => {
      const vh = window.innerHeight || document.documentElement.clientHeight;
      pending.forEach((el) => {
        // detached(hx-boost swap 으로 분리된) 요소는 pending 에서 제거 — rect 가 0 이라 영원히
        // 미발동해 scroll/resize 리스너가 해제되지 않고 누적(메모리 누수)되는 것을 차단.
        // Drop detached elements (removed by hx-boost swap): their rect is 0 so they never fire
        // and would keep the scroll/resize listeners alive forever.
        if (!el.isConnected) {
          pending.delete(el);
          io.unobserve(el);
          return;
        }
        const r = el.getBoundingClientRect();
        if (r.top < vh && r.bottom > 0) {
          fire(el);
          io.unobserve(el);
        }
      });
      if (pending.size === 0) {
        window.removeEventListener("scroll", sweep);
        window.removeEventListener("resize", sweep);
      }
    };
    requestAnimationFrame(() => requestAnimationFrame(() => {
      sweep();
      if (pending.size > 0) {
        window.addEventListener("scroll", sweep, { passive: true });
        window.addEventListener("resize", sweep, { passive: true });
      }
    }));
  }

  /* ----- 1. Entry animations (stagger via --idx) -------------------------- */
  function setupEntryAnimations() {
    document.body.classList.add("fx-ready");

    const groups = [
      ".kpi-row",
      ".tk-grid",
      ".tk-grid--3",
      ".tk-grid--4",
      ".tk-grid--5",
      ".repo-grid",
      ".breakdown",
      ".freq-list",
      ".reason-list",
      ".detail-grid",
      ".dash-grid",
    ];
    groups.forEach((sel) => {
      document.querySelectorAll(sel).forEach((container) => {
        Array.from(container.children).forEach((child, idx) => {
          child.style.setProperty("--idx", idx);
        });
      });
    });

    const targets = freshOnly(
      document.querySelectorAll(
        ".fx, .kpi, .principle, .full-card, .repo-card, .demo-grid, .detail-hero, .swatch, .tk-card, .freq-row, .reason-row, .breakdown__row, .issue, .pager, .alert, .section__head, .frame"
      ),
      "entry"
    );
    targets.forEach((el) => el.classList.add("fx-enter"));

    if (reduced()) {
      targets.forEach((el) => el.classList.add("is-in-view"));
      return;
    }

    onceInView(targets, (el) => {
      el.classList.add("is-in-view");
    });
  }

  /* ----- 2. Count-up animation ------------------------------------------- */
  function easeOutCubic(t) { return 1 - Math.pow(1 - t, 3); }

  // 🔴 끝값은 서버가 쓴 글자 원문(`original`)이다 — `formatNumber` 의 `toLocaleString()` 은 브라우저 로케일로 자릿수를 묶어
  //    1000 이상을 «1,234» · «1.234» 로 끝냈다(회고 원장 L04 P2-63). 도중 값의 자릿수 구분은 원문을 따른다(`grouped`).
  // The final text is the server's original; mid-animation grouping follows the original.
  function animateNumber(textNode, target, duration = 1100, suffix = "", prefix = "", decimals = null, original = null) {
    const grouped = /\d,\d{3}/.test(original || "");
    if (reduced()) {
      textNode.nodeValue = original !== null ? original : prefix + formatNumber(target, decimals, grouped) + suffix;
      return;
    }
    const start = performance.now();
    const initial = 0;

    function step(now) {
      // 🔴 하한 0 — rAF 시각(프레임 시작)이 start(호출 시각)보다 이를 수 있다. 음수면 easeOutCubic 이
      //    음수를 내 «-2.3» 같은 값이 한 프레임 그려졌다(개요 20회 중 6회 실측).
      // Clamp at 0: the rAF timestamp can precede `start`, which painted a negative first frame.
      const t = Math.min(Math.max((now - start) / duration, 0), 1);
      const eased = easeOutCubic(t);
      const v = initial + (target - initial) * eased;
      if (t < 1) {
        textNode.nodeValue = prefix + formatNumber(v, decimals, grouped) + suffix;
        requestAnimationFrame(step);
      } else {
        textNode.nodeValue = original !== null ? original : prefix + formatNumber(target, decimals, grouped) + suffix;
      }
    }
    requestAnimationFrame(step);
  }

  // decimals = 서버가 쓴 소수 자릿수 — 끝값이 서버 표기와 같게(«50.0%» 가 «50%» 로 바뀌었다).
  // grouped = 서버 글자에 자릿수 구분 쉼표가 있는가 — 브라우저 로케일이 아니라 서버 표기를 따른다(P2-63).
  // decimals = the server's decimal places; grouped = whether the server's text uses comma grouping.
  function formatNumber(v, decimals = null, grouped = false) {
    const int = (n) => (grouped ? Math.round(n).toLocaleString("en-US") : String(Math.round(n)));
    if (decimals !== null) {
      return decimals > 0 ? v.toFixed(decimals) : int(v);
    }
    const isFloat = Math.abs(v - Math.round(v)) > 0.01;
    if (isFloat) return v.toFixed(1);
    return int(v);
  }

  // 숫자가 든 첫 글자 노드 / the first text node that holds a number
  function numericTextNode(el) {
    return Array.from(el.childNodes).find((node) => node.nodeType === 3 && /\d/.test(node.nodeValue));
  }

  function setupCountUp() {
    // 🔴 «동작 줄이기» 면 서버 글자를 건드리지 않는다 — «0» 을 먼저 칠했다가 화면에 들어올 때 끝값으로 뛰었다
    //    (회고 원장 L04 P2-62). Under reduced motion the server's text is left alone (no "0" pre-fill).
    if (reduced()) return;
    // Match: leading number in elements with count-up role
    const candidates = freshOnly(
      document.querySelectorAll(".kpi__value, .repo-card__score, .detail-hero__num, .reason-row__count, .freq-row__count, .breakdown__val"),
      "countup"
    );
    const targets = [];
    candidates.forEach((el) => {
      // 🔴 cross-closure 가드: hx-boost body swap 은 effects.js(<body> 외부 스크립트)를 재실행해
      // 새 IIFE 클로저(독립 seen WeakMap)를 만든다. 먼저 실행된 클로저가 점수 텍스트를 "0" 으로
      // pre-fill 한 뒤, 다른 클로저의 setupCountUp 이 그 "0" 을 target 으로 재-parse 하면 0→0
      // 애니메이션으로 "0/100" 에 고착된다(운영 사고 2026-07-09). seen(클로저별)은 이를 못 막으므로
      // DOM 속성(모든 클로저 공유)으로 최초 캡처한 클로저만 소유하게 하고, 이후 어떤 클로저도
      // 재-parse/재-pre-fill 하지 않게 한다 — target 오염을 원천 차단(안전망은 fire 만 보장, target 무관).
      // Cross-closure guard: an hx-boost body swap re-runs effects.js (an external <body> script),
      // spawning a new IIFE closure with its own `seen` WeakMap. If an earlier closure pre-filled the
      // score text to "0", a later closure's setupCountUp would re-parse that "0" as target=0 → 0→0
      // freeze ("0/100"). The per-closure `seen` can't stop it, so a DOM attribute (shared across all
      // closures) lets only the first closure own the node; later closures skip it — sealing the target
      // corruption at its source (the onceInView safety net only guarantees fire, not the target value).
      if (el.dataset.cuBound) return;
      const node = numericTextNode(el);
      if (!node) return;
      const txt = node.nodeValue.trim();
      const m = txt.match(/-?\d+(?:\.\d+)?/);
      const target = parseFloat(m[0]);
      const suffix = txt.slice(m.index + m[0].length); // anything after number (e.g., %)
      // 숫자 앞 글자(예: «+»·«$»)와 소수 자릿수도 서버 표기 그대로 — 끝값이 서버 글자와 같아야 한다.
      // Keep the prefix and the server's decimal places so the final text equals the server's.
      const prefix = txt.slice(0, m.index);
      const decimals = (m[0].split(".")[1] || "").length;
      // 최초 캡처한 클로저가 이 노드를 소유 — 이후 클로저는 위 가드로 skip (재캡처 차단).
      // The first closure to capture owns this node; later closures skip it via the guard above.
      el.dataset.cuBound = "1";
      // 원문(공백 포함)을 그대로 쥔다 — 끝값은 이것이다(P2-63). Keep the original text: it is the final value.
      el.dataset.cuFinal = node.nodeValue;
      targets.push({ node, target, suffix, prefix, decimals, host: el, original: node.nodeValue });
      // pre-fill 0 so the initial paint isn't the final number
      node.nodeValue = prefix + formatNumber(0, decimals) + suffix;
    });
    onceInView(targets.map((t) => t.host), (host) => {
      const t = targets.find((x) => x.host === host);
      if (t) animateNumber(t.node, t.target, 1100, t.suffix, t.prefix, t.decimals, t.original);
    });
  }

  /* ----- 3. Score-bar grow-in -------------------------------------------- */
  function setupScoreBars() {
    // 🔴 cross-closure 가드 (count-up dataset.cuBound 와 동형): hx-boost 재실행으로 생긴
    // 다른 IIFE 클로저가 먼저 pre-fill 한 "0%" 를 dataset.sbPct 로 재캡처(→ 바 폭 0% 고착)하는
    // 것을 DOM 속성(전 클로저 공유)으로 차단 — 최초 클로저만 소유(개요 카드: 점수 숫자 바로 위 바).
    // Cross-closure guard (mirrors count-up's dataset.cuBound): block a later hx-boost closure
    // from re-capturing the pre-filled "0%" into dataset.sbPct (→ 0%-width freeze on the same
    // overview card, directly above the score number). Only the first closure owns a bar.
    const fresh = freshOnly(document.querySelectorAll(".score-bar"), "scorebar");
    const bars = [];
    fresh.forEach((bar) => {
      if (bar.dataset.sbBound) return;
      const inline = bar.style.getPropertyValue("--sb-pct").trim();
      if (!inline) return;
      bar.dataset.sbBound = "1";
      bar.dataset.sbPct = inline;
      bar.style.setProperty("--sb-pct", "0%");
      bars.push(bar);
    });
    if (reduced()) {
      bars.forEach((b) => b.style.setProperty("--sb-pct", b.dataset.sbPct));
      return;
    }
    onceInView(bars, (b) => {
      // small stagger
      const delay = 80 + Math.random() * 120;
      setTimeout(() => b.style.setProperty("--sb-pct", b.dataset.sbPct), delay);
    });
  }

  /* ----- 4. Frequent issue bars ------------------------------------------ */
  function setupFreqBars() {
    // 🔴 cross-closure 가드 (score-bar 와 동형): 다른 클로저가 pre-fill 된 "0%" 폭을
    // dataset.targetWidth 로 재캡처하는 것을 DOM 속성으로 차단 — 최초 클로저만 소유.
    // Cross-closure guard (mirrors score-bar): block a later closure re-capturing the
    // pre-filled "0%" width into dataset.targetWidth. Only the first closure owns a fill.
    const fresh = freshOnly(document.querySelectorAll(".freq-row__bar-fill"), "freqbar");
    const fills = [];
    fresh.forEach((fill) => {
      if (fill.dataset.fbBound) return;
      // 템플릿은 폭을 `--bar-pct` 로 준다 / the template gives the share as `--bar-pct`
      fill.dataset.fbBound = "1";
      fill.dataset.targetWidth = fill.style.getPropertyValue("--bar-pct").trim() || "0%";
      fill.style.width = "0%";
      fills.push(fill);
    });
    if (reduced()) {
      fills.forEach((f) => (f.style.width = f.dataset.targetWidth));
      return;
    }
    onceInView(fills.map((f) => f.closest(".freq-row")), (row) => {
      const f = row.querySelector(".freq-row__bar-fill");
      if (f) {
        const delay = (parseInt(row.style.getPropertyValue("--idx")) || 0) * 80;
        setTimeout(() => (f.style.width = f.dataset.targetWidth), delay);
      }
    });
  }

  /* ----- 5. SVG chart line draw-in --------------------------------------- */
  function setupChartLines() {
    const fresh = freshOnly(document.querySelectorAll("svg path[d]"), "chartline");
    fresh.forEach((path) => {
      // Only animate stroked lines, not filled areas
      const stroke = path.getAttribute("stroke");
      if (!stroke || stroke === "none") return;
      const fill = path.getAttribute("fill");
      if (fill && fill !== "none" && !fill.startsWith("url")) return;
      // Skip paths that already have a dasharray pattern (like dashed reference lines)
      if (path.getAttribute("stroke-dasharray")) return;
      try {
        const len = path.getTotalLength();
        if (len < 4) return;
        path.dataset.len = len;
        path.style.strokeDasharray = `${len}`;
        path.style.strokeDashoffset = `${len}`;
      } catch (e) {}
    });
    const paths = fresh.filter((p) => p.dataset.len);
    if (reduced()) {
      paths.forEach((p) => (p.style.strokeDashoffset = "0"));
      return;
    }
    const svgs = Array.from(new Set(paths.map((p) => p.closest("svg")).filter(Boolean)));
    onceInView(svgs, (svg) => {
      svg.querySelectorAll("path[data-len]").forEach((p, idx) => {
        p.style.transition = "stroke-dashoffset 1500ms cubic-bezier(0.16, 1, 0.3, 1)";
        p.style.transitionDelay = `${idx * 100}ms`;
        // Use rAF to ensure transition kicks in
        requestAnimationFrame(() => {
          p.style.strokeDashoffset = "0";
        });
      });
      // also fade-in circles (data points)
      svg.querySelectorAll("circle").forEach((c, idx) => {
        c.style.opacity = "0";
        c.style.transform = "scale(0.4)";
        c.style.transformOrigin = "center";
        c.style.transformBox = "fill-box";
        c.style.transition = "opacity 400ms ease-out, transform 400ms cubic-bezier(0.34, 1.56, 0.64, 1)";
        setTimeout(() => {
          c.style.opacity = "1";
          c.style.transform = "scale(1)";
        }, 600 + idx * 80);
      });
    });
  }

  /* ----- 6. SVG donut segments grow -------------------------------------- */
  function setupChartDonuts() {
    const donutSvgs = freshOnly(
      Array.from(document.querySelectorAll("svg")).filter(
        (svg) => svg.querySelectorAll("circle[stroke-dasharray]").length >= 2
      ),
      "donut"
    );
    donutSvgs.forEach((svg) => {
      svg.querySelectorAll("circle[stroke-dasharray]").forEach((seg) => {
        const orig = seg.getAttribute("stroke-dasharray");
        if (!orig) return;
        seg.dataset.dasharray = orig;
        seg.setAttribute("stroke-dasharray", "0 9999");
      });
    });
    if (reduced()) {
      donutSvgs.forEach((svg) =>
        svg.querySelectorAll("circle[data-dasharray]").forEach((seg) => {
          seg.setAttribute("stroke-dasharray", seg.dataset.dasharray);
        })
      );
      return;
    }
    onceInView(donutSvgs, (svg) => {
      svg.querySelectorAll("circle[data-dasharray]").forEach((seg, idx) => {
        seg.style.transition = "stroke-dasharray 900ms cubic-bezier(0.16, 1, 0.3, 1)";
        seg.style.transitionDelay = `${200 + idx * 120}ms`;
        requestAnimationFrame(() => seg.setAttribute("stroke-dasharray", seg.dataset.dasharray));
      });
    });
  }

  /* ----- 7. Smooth scroll for in-page anchors ---------------------------- */
  function setupSmoothScroll() {
    freshOnly(document.querySelectorAll('a[href^="#"]'), "smoothscroll").forEach((a) => {
      a.addEventListener("click", (e) => {
        const id = a.getAttribute("href").slice(1);
        if (!id) return;
        const target = document.getElementById(id);
        if (!target) return;
        e.preventDefault();
        const offset = 80;
        const y = target.getBoundingClientRect().top + window.scrollY - offset;
        window.scrollTo({ top: y, behavior: reduced() ? "auto" : "smooth" });
      });
    });
  }

  /* ----- 8. Subtle magnetic hover on cards ------------------------------- */
  function setupMagnetic() {
    if (reduced()) return;
    const targets = freshOnly(document.querySelectorAll(".kpi, .repo-card, .principle"), "magnetic");
    targets.forEach((el) => {
      let raf = null;
      el.addEventListener("mousemove", (e) => {
        if (raf) cancelAnimationFrame(raf);
        raf = requestAnimationFrame(() => {
          const r = el.getBoundingClientRect();
          const x = (e.clientX - r.left) / r.width - 0.5;
          const y = (e.clientY - r.top) / r.height - 0.5;
          el.style.setProperty("--mx", `${x * 100}%`);
          el.style.setProperty("--my", `${y * 100}%`);
          el.style.setProperty("--tilt-x", `${-y * 1.5}deg`);
          el.style.setProperty("--tilt-y", `${x * 1.5}deg`);
        });
      });
      el.addEventListener("mouseleave", () => {
        el.style.setProperty("--tilt-x", "0deg");
        el.style.setProperty("--tilt-y", "0deg");
      });
    });
  }

  function init() {
    // 일괄 dispose 없음 — 사유는 상단 `seen`/안전망 주석 참조.
    // No blanket dispose here — see the safety-net comment above.
    try {
      setupEntryAnimations();
      setupCountUp();
      setupScoreBars();
      setupFreqBars();
      setupChartLines();
      setupChartDonuts();
      setupSmoothScroll();
      setupMagnetic();
    } finally {
      // 첫 그림 표식(base.html <head>) 해제 — 이제부터 등장 전 상태는 .fx-enter·.reveal 이 맡는다.
      //   중간 setup 이 던져도 떼야 한다: 안 떼면 5s 안전망까지 화면이 비어 보인다.
      // Drop the first-paint flag; .fx-enter/.reveal own the pre-entrance state from here on.
      document.documentElement.classList.remove("fx-pending");
    }
  }
})();
