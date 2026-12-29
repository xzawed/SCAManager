// 두 설정이 함께 쓰는 룰. TypeScript 파일에서는 정상 코드를 오판하는 코어 룰 셋을 끄고 바꿔 끼운다.
// Rules shared by both configs. For TypeScript files, three core rules that misjudge correct code are replaced.
//
//   no-redeclare   함수 오버로드를 재선언으로 본다 → `let` · `const` · `class` 의 중복만 보는 아래 룰
//                  treats overloads as redeclarations; the rule below reports only duplicate let, const and class
//   no-unused-vars 생성자 속성 · 함수 타입의 매개변수를 안 쓴 것으로 본다 → 플러그인의 같은 룰
//                  flags parameter properties and names inside function types; the plugin's version does not
//   no-undef       다른 파일 · 패키지가 선언한 타입을 모른다 → 값으로 쓴 이름만 보는 아래 룰. tsc 는 문법만 보므로
//                  이름 오타를 잡는 유일한 검사다
//                  does not know types declared elsewhere; the rule below looks only at names used as values and is
//                  the only check for a misspelled name, since tsc checks syntax only
import tsPlugin from "@typescript-eslint/eslint-plugin";

const noUndefinedValue = {
  meta: { type: "problem", schema: [], messages: { undef: "'{{name}}' is not defined." } },
  create(context) {
    return {
      "Program:exit"(node) {
        const seen = new Set(); // 이름마다 한 번만 / once per name
        for (const { identifier, isValueReference } of context.sourceCode.getScope(node).through) {
          const { parent } = identifier;
          const asksIfDefined = parent.type === "UnaryExpression" && parent.operator === "typeof";
          const inTypeQuery = parent.type === "TSTypeQuery" || parent.type === "TSQualifiedName";
          if (isValueReference && !asksIfDefined && !inTypeQuery && !seen.has(identifier.name)) {
            seen.add(identifier.name);
            context.report({ node: identifier, messageId: "undef", data: { name: identifier.name } });
          }
        }
      },
    };
  },
};

const noDuplicateBinding = {
  meta: { type: "problem", schema: [], messages: { again: "'{{name}}' is already defined." } },
  create(context) {
    const blockScoped = (def) => def.type === "ClassName" || (def.type === "Variable" && def.parent.kind !== "var");
    return {
      "Program:exit"() {
        for (const { name, defs } of context.sourceCode.scopeManager.scopes.flatMap((scope) => scope.variables)) {
          for (const { name: node } of defs.filter(blockScoped).slice(1)) {
            context.report({ node, messageId: "again", data: { name } });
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
    const { sourceCode } = context;
    // 파일 맨 바깥의 이름만 — 안쪽의 같은 이름은 다른 변수다 / top-level names only; inner ones are other variables
    const mark = (...names) => names.forEach((name) => sourceCode.markVariableAsUsed(name, sourceCode.ast));
    return {
      JSXOpeningElement: () => mark("React", "h", "jsx"),
      JSXFragment: () => mark("React", "h", "jsx", "Fragment"),
    };
  },
};

// 플러그인은 룰 하나만 등록한다 — 타입 정보가 필요한 룰을 분석 대상의 주석이 켜면 eslint 가 죽는다.
// Only one plugin rule is registered: an inline comment in the analyzed file could otherwise switch on a type-aware
// rule and crash eslint.
export const plugins = {
  "@typescript-eslint": { rules: { "no-unused-vars": tsPlugin.rules["no-unused-vars"] } },
  scamanager: {
    rules: { "no-undef": noUndefinedValue, "no-redeclare": noDuplicateBinding, "jsx-uses-factory": jsxUsesFactory },
  },
};

export const tsRules = {
  "no-redeclare": "off",
  "no-unused-vars": "off",
  "no-undef": "off",
  "@typescript-eslint/no-unused-vars": "warn",
  "scamanager/no-undef": "warn",
  "scamanager/no-redeclare": "error",
};
