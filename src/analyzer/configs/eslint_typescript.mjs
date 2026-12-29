// TypeScript 파일의 룰 — 두 설정(.ts · .tsx)이 함께 쓴다. 정상 코드를 오판하는 코어 룰 셋을 끄고 바꿔 끼운다.
// Rules for TypeScript files, shared by both configs; three core rules that misjudge correct code are replaced.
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
        for (const { identifier, isValueReference } of context.sourceCode.getScope(node).through) {
          const { parent } = identifier;
          const asksIfDefined = parent.type === "UnaryExpression" && parent.operator === "typeof";
          const inTypeQuery = parent.type === "TSTypeQuery" || parent.type === "TSQualifiedName";
          if (isValueReference && !asksIfDefined && !inTypeQuery) {
            context.report({ node: identifier, messageId: "undef", data: { name: identifier.name } });
          }
        }
      },
    };
  },
};

// 플러그인은 룰 하나만 등록한다 — 타입 정보가 필요한 룰을 분석 대상의 주석이 켜면 eslint 가 죽는다.
// Only one plugin rule is registered: an inline comment in the analyzed file could otherwise switch on a type-aware
// rule and crash eslint.
export const tsPlugins = {
  "@typescript-eslint": { rules: { "no-unused-vars": tsPlugin.rules["no-unused-vars"] } },
  scamanager: { rules: { "no-undef": noUndefinedValue } },
};

export const tsRules = {
  "no-redeclare": "off",
  "no-unused-vars": "off",
  "no-undef": "off",
  "@typescript-eslint/no-unused-vars": "warn",
  "scamanager/no-undef": "warn",
};
