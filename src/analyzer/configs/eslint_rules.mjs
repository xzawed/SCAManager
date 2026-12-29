// 두 설정이 함께 쓰는 룰. TypeScript 파일에서는 정상 코드를 오판하는 코어 룰 셋을 끄고 바꿔 끼운다.
// Rules shared by both configs. For TypeScript files, three core rules that misjudge correct code are replaced.
//
//   no-redeclare   함수 오버로드를 재선언으로 본다 / treats overloads as redeclarations
//   no-unused-vars 생성자 속성 · 함수 타입의 매개변수를 안 쓴 것으로 본다 → 플러그인의 같은 룰
//                  flags parameter properties and names inside function types; the plugin's version does not
//   no-undef       다른 파일 · 패키지가 선언한 타입을 모른다 → 값으로 쓴 이름만 보는 아래 룰. tsc 가 못 읽는 파일의
//                  이름 오타를 잡는 유일한 검사다
//                  does not know types declared elsewhere; the rule below looks only at names used as values and is
//                  the only check for a misspelled name in a file tsc cannot read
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

// 옛 JSX 변환은 코드에 드러나지 않게 `React` 를 쓴다 — JSX 가 있으면 쓴 것으로 표시한다.
// The classic JSX transform uses `React` implicitly, so mark it as used wherever JSX appears.
const jsxUsesReact = {
  meta: { type: "problem", schema: [] },
  create(context) {
    const mark = (node) => void context.sourceCode.markVariableAsUsed("React", node);
    return { JSXOpeningElement: mark, JSXFragment: mark };
  },
};

// 플러그인은 룰 하나만 등록한다 — 타입 정보가 필요한 룰을 분석 대상의 주석이 켜면 eslint 가 죽는다.
// Only one plugin rule is registered: an inline comment in the analyzed file could otherwise switch on a type-aware
// rule and crash eslint.
export const plugins = {
  "@typescript-eslint": { rules: { "no-unused-vars": tsPlugin.rules["no-unused-vars"] } },
  scamanager: { rules: { "no-undef": noUndefinedValue, "jsx-uses-react": jsxUsesReact } },
};

export const tsRules = {
  "no-redeclare": "off",
  "no-unused-vars": "off",
  "no-undef": "off",
  "@typescript-eslint/no-unused-vars": "warn",
  "scamanager/no-undef": "warn",
};
