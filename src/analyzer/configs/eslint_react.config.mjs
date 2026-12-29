// 런타임 eslint 분석기 설정 — JSX/TSX 전용 (#1226)
// Runtime eslint analyzer config — JSX/TSX only (#1226).
//
// 설계 배경(`.mjs` 인 이유 · `files` glob 필수)은 같은 디렉토리의 `eslint.config.mjs` 머리말 참조.
// See the header of `eslint.config.mjs` in this directory for why this is `.mjs` and why the
// `files` glob is mandatory.
//
// 🔴 eslint-plugin-react 는 쓰지 않는다: JSX **구문 파싱**은 `ecmaFeatures.jsx` 만으로 충분하다(실측 확인).
//    React 전용 룰(react/*)이 필요해지면 devDependency 로 편입할 것 — 이 설정의 import 는 리포
//    node_modules 에서만 풀린다(전역 설치는 설정 위치에서 보이지 않는다).
// 🔴 No eslint-plugin-react: `ecmaFeatures.jsx` alone is enough to *parse* JSX (verified). Add it as a
//    devDependency if react/* rules are ever needed — this config's imports resolve only from the
//    repo node_modules (a global install is not visible from the config's location).
import tsPlugin from "@typescript-eslint/eslint-plugin";
import tsParser from "@typescript-eslint/parser";
import known from "globals";

// 표준 이름과 시험 도구의 이름 — 모르면 정상 코드의 `fetch` · `describe` 가 «정의되지 않음» 으로 감점된다.
// Standard and test-runner names; without them correct code using `fetch` or `describe` loses points.
const globals = {
  ...known.browser,
  ...known.node,
  ...known.jest,
  ...known.mocha,
  ...known.vitest,
  React: "readonly",
};

const rules = {
  "no-unused-vars": "warn",
  "no-eval": "error",
  "no-implied-eval": "error",
  "no-new-func": "error",
  "no-console": "warn",
  eqeqeq: "warn",
  "no-var": "warn",
  "prefer-const": "warn",
  "no-undef": "warn",
  // 이름을 알리는 `/* global describe */` 주석은 재선언이 아니다.
  // A `/* global describe */` comment is not a redeclaration.
  "no-redeclare": ["error", { builtinGlobals: false }],
};

// TypeScript 에서 코어 룰 둘은 정상 코드를 감점한다 — 오버로드(no-redeclare) · 생성자 속성과 함수 타입의
// 매개변수(no-unused-vars). `no-undef` 는 켜 둔다 — tsc 가 못 읽는 파일의 이름 오타를 잡는 유일한 검사다.
// 플러그인은 룰 하나만 등록한다 — 타입 정보가 필요한 룰을 분석 대상의 주석이 켜면 eslint 가 죽는다.
// Two core rules misjudge correct TypeScript. `no-undef` stays on: it is the only check that catches a misspelled
// name in a file tsc cannot read. Only one plugin rule is registered: an inline comment in the analyzed file could
// otherwise switch on a type-aware rule and crash eslint.
const tsRules = {
  ...rules,
  "no-redeclare": "off",
  "no-unused-vars": "off",
  "@typescript-eslint/no-unused-vars": "warn",
};
// 타입 이름은 파서의 라이브러리 목록에서, 타입 선언 패키지의 이름공간은 여기서 안다.
// Type names come from the parser's lib list; namespaces of the common type packages are listed here.
const tsLib = ["dom", "esnext"];
const tsGlobals = { ...globals, NodeJS: "readonly", JSX: "readonly" };
const tsPlugins = {
  "@typescript-eslint": { rules: { "no-unused-vars": tsPlugin.rules["no-unused-vars"] } },
};

export default [
  {
    files: ["**/*.jsx"],
    languageOptions: {
      ecmaVersion: "latest",
      sourceType: "module",
      parserOptions: { ecmaFeatures: { jsx: true } },
      globals,
    },
    rules,
  },
  {
    files: ["**/*.tsx"],
    languageOptions: {
      parser: tsParser,
      ecmaVersion: "latest",
      sourceType: "module",
      parserOptions: { ecmaFeatures: { jsx: true }, lib: tsLib },
      globals: tsGlobals,
    },
    plugins: tsPlugins,
    rules: tsRules,
  },
];
