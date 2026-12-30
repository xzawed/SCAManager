// 두 설정이 함께 쓰는 룰. TypeScript 파일에서는 정상 코드를 오판하는 코어 룰 셋을 끄고 바꿔 끼운다.
// Rules shared by both configs. For TypeScript files, three core rules that misjudge correct code are replaced.
//
//   no-redeclare   함수 오버로드를 재선언으로 본다. 진짜 중복 선언은 tsc 가 잡는다(`.d.ts` 제외)
//                  treats overloads as redeclarations; tsc reports real duplicates, except in `.d.ts`
//   no-unused-vars 생성자 속성 · 함수 타입의 매개변수를 안 쓴 것으로 본다 → 플러그인의 같은 룰
//                  flags parameter properties and names inside function types; the plugin's version does not
//   no-undef       다른 파일 · 패키지가 선언한 타입을 모른다 → 값으로 쓴 이름만 보는 아래 룰. tsc 의 이름 진단은 세지 않으므로
//                  이름 오타를 잡는 유일한 검사다
//                  does not know types declared elsewhere; the rule below looks only at names used as values and is
//                  the only check for a misspelled name, since tsc findings about names are not counted
import tsPlugin from "@typescript-eslint/eslint-plugin";
import known from "globals";

// 표준 이름과 시험 도구의 이름 — 모르면 정상 코드의 `fetch` · `describe` 가 «정의되지 않음» 으로 감점된다. 시험 도구와 서비스
// 워커의 이름도 모든 파일에 알린다 — 그런 파일을 경로나 본문으로 가려 좁히면 못 알아본 정상 파일이 감점된다.
// Standard and test-runner names; without them correct code using `fetch` or `describe` loses points. Test-runner and
// service-worker names go to every file: telling such files apart by path or text penalises the correct ones it misses.
export const globals = {
  ...known.browser,
  ...known.serviceworker,
  ...known.node,
  ...known.jest,
  ...known.mocha,
  ...known.vitest,
  ...known.jasmine,
  ...known.jquery,
  React: "readonly",
};

// TypeScript 에서 바꿔 끼운 룰은 이름이 달라 원래 이름으로 끈 `eslint-disable` 주석을 eslint 가 잇지 못한다 — 룰이 직접 본다.
// 바꿔 끼운 이름으로 적은 주석과 이름 없이 모두 끈 주석도 본다: 이름마다 한 번만 알리는 룰이 꺼진 자리에서 그 한 번을 쓰지 않게 한다.
// Replaced rules have another id, so eslint cannot match `eslint-disable <core name>`; the rule checks it itself.
// Directives naming the replacement and blanket ones count too, so a rule that reports once per name does not spend
// that report on a disabled line.
function disabledAt({ id, sourceCode }, rule) {
  const unquoted = (name) => name.trim().replace(/^(['"]?)(.*)\1$/su, "$2");
  const covers = ({ value }) => !value.trim() || value.split(",").some((name) => [rule, id].includes(unquoted(name)));
  const directives = sourceCode.getDisableDirectives().directives.filter(covers);
  return ({ line, column }) => {
    let off = false; // 앞선 disable · enable 가운데 마지막 것이 정한다 / the last block directive before the spot decides
    for (const { type, node } of directives) {
      const { start, end } = node.loc;
      if (type === "disable-line" && start.line === line) return true;
      if (type === "disable-next-line" && end.line + 1 === line) return true;
      const before = start.line < line || (start.line === line && start.column <= column);
      if (before && (type === "disable" || type === "enable")) off = type === "disable";
    }
    return off;
  };
}

// 모듈 선언(`namespace A.B` · `declare global` · `declare module "x"`)의 자리 — 바깥 선언의 이름부터 잇는다. 자리가 같으면 한 namespace 다.
// 모듈 선언 안의 `global` 은 전역을 넓히므로 바깥 자리를 버린다.
// Where a module declaration lives, outer declarations first; blocks with the same place are one namespace. A `global`
// inside a module declaration widens the global scope, so it drops the outer place.
const nameParts = (id) => (id.type === "TSQualifiedName" ? [...nameParts(id.left), id.right.name] : [id.name ?? JSON.stringify(id.value)]);
const placeOf = (modules) =>
  modules.reduce((place, m) => (m.kind === "global" ? ["declare global"] : [...place, ...nameParts(m.id)]), []);
const key = (place) => JSON.stringify(place);
function enclosing(node) {
  const found = [];
  for (let at = node; at; at = at.parent) if (at.type === "TSModuleDeclaration") found.unshift(at);
  return found;
}

// 같은 파일의 다른 블록이 알려 준 값의 이름을 자리마다 모은다. 선언만 있는 블록은 모두, 그 밖에는 `export` 한 것만 보인다.
// Value names other blocks of this file make visible, by place: everything in an ambient block, else only exports.
function namesByPlace(sourceCode, modules, declarationFile) {
  const names = new Map();
  const add = (place, name) => names.set(key(place), (names.get(key(place)) ?? new Set()).add(name));
  for (const module of modules.filter((m) => m.body)) {
    const outer = enclosing(module);
    const place = placeOf(outer);
    const ambient = declarationFile || outer.some((m) => m.declare);
    // `namespace A.B` 는 A 안에 B 를 내보낸다 / `namespace A.B` exports B from A
    const inner = module.kind === "global" ? [] : nameParts(module.id).slice(1);
    inner.forEach((name, i) => add(place.slice(0, i - inner.length), name));
    for (const { name, defs, isValueVariable } of sourceCode.getScope(module.body).variables) {
      const exported = defs.some((d) => (d.parent ?? d.node).parent.type === "ExportNamedDeclaration");
      if (isValueVariable && (ambient || exported)) add(place, name);
    }
  }
  return (place, name) => names.get(key(place))?.has(name);
}

const noUndefinedValue = {
  meta: { type: "problem", schema: [], messages: { undef: "'{{name}}' is not defined." } },
  create(context) {
    const modules = [];
    return {
      TSModuleDeclaration: (node) => modules.push(node),
      "Program:exit"(node) {
        const seen = new Set(); // 이름마다 한 번만 / once per name
        const disabled = disabledAt(context, "no-undef");
        const declares = namesByPlace(context.sourceCode, modules, context.filename.endsWith(".d.ts"));
        const declaredElsewhere = ({ name, parent }) => {
          // 쓰는 쪽에서는 `global` 안이라도 바깥 모듈의 이름이 보인다 / a use inside `global` still sees the outer module
          const outer = enclosing(parent);
          const places = [["declare global"], ...outer.map((_, i) => placeOf(outer.slice(0, i + 1)))];
          return places.some((place) => place.some((_, i) => declares(place.slice(0, i + 1), name)));
        };
        for (const { identifier, isValueReference } of context.sourceCode.getScope(node).through) {
          const { parent } = identifier;
          const asksIfDefined = parent.type === "UnaryExpression" && parent.operator === "typeof";
          const inTypeQuery = parent.type === "TSTypeQuery" || parent.type === "TSQualifiedName";
          if (!isValueReference || asksIfDefined || inTypeQuery || seen.has(identifier.name)) continue;
          if (!disabled(identifier.loc.start) && !declaredElsewhere(identifier)) {
            seen.add(identifier.name);
            context.report({ node: identifier, messageId: "undef", data: { name: identifier.name } });
          }
        }
      },
    };
  },
};

// JSX 변환은 코드에 드러나지 않게 `React` · `h` 등을 쓴다 — JSX 가 있으면 쓴 것으로 표시한다.
// JSX transforms use `React`, `h` and the like implicitly, so mark them as used wherever JSX appears.
const jsxUsesFactory = {
  meta: { type: "problem", schema: [] },
  create(context) {
    // JSX 가 있는 자리에서 가장 가까운 이름을 쓴다 / JSX resolves to the nearest binding
    const mark = (...names) => (node) => names.forEach((name) => context.sourceCode.markVariableAsUsed(name, node));
    return {
      JSXOpeningElement: mark("React", "h", "jsx"),
      JSXFragment: mark("React", "h", "jsx", "Fragment"),
    };
  },
};

// 타입에만 쓰는 상수(`typeof ROLES`)는 쓴 것이다 — 플러그인은 그것도 지적한다.
// A constant used only through `typeof` is used; the plugin reports it anyway.
const pluginUnused = tsPlugin.rules["no-unused-vars"];
const noUnusedVars = {
  ...pluginUnused,
  create(context) {
    const disabled = disabledAt(context, "no-unused-vars");
    const report = (found) =>
      found.messageId === "usedOnlyAsType" || disabled((found.loc ?? found.node.loc).start) || context.report(found);
    return pluginUnused.create(Object.create(context, { report: { value: report } }));
  },
};

// 플러그인은 룰 하나만 등록한다 — 타입 정보가 필요한 룰을 분석 대상의 주석이 켜면 eslint 가 죽는다.
// Only one plugin rule is registered: an inline comment in the analyzed file could otherwise switch on a type-aware
// rule and crash eslint.
export const plugins = {
  "@typescript-eslint": { rules: { "no-unused-vars": noUnusedVars } },
  scamanager: { rules: { "no-undef": noUndefinedValue, "jsx-uses-factory": jsxUsesFactory } },
};

export const tsRules = {
  "no-redeclare": "off",
  "no-unused-vars": "off",
  "no-undef": "off",
  "@typescript-eslint/no-unused-vars": "warn",
  "scamanager/no-undef": "warn",
};
