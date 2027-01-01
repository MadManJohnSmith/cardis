// Bug-only JavaScript lint configuration, mirroring pyproject.toml's ruff policy.
// Deliberately omits formatting/style rules; catches static defects only.
const BUG_RULES = {
  "no-dupe-keys": "error",
  "no-redeclare": "error",
  "no-unreachable": "error",
  "no-unused-vars": "error",
};

export default [
  {
    ignores: [
      "node_modules/**",
      "port/pkg/**",
      "site/viewer/pkg/**",
      "site/viewer/three.module.min.js",
    ],
  },
  {
    // ES modules: viewer modules, Node scripts, tests, and this config.
    files: ["**/*.js", "**/*.mjs"],
    ignores: ["site/*.js", "site/viewer/i18n.js"],
    languageOptions: {
      ecmaVersion: "latest",
      sourceType: "module",
    },
    rules: BUG_RULES,
  },
  {
    // Classic browser scripts loaded without type="module".
    files: ["site/*.js", "site/viewer/i18n.js"],
    languageOptions: {
      ecmaVersion: "latest",
      sourceType: "script",
    },
    rules: BUG_RULES,
  },
];
