import js from "@eslint/js";
import html from "eslint-plugin-html";
import globals from "globals";
import ts from "typescript-eslint";

const browserFunctions = ["createReplyActions", "copyChatText", "renderForecast", "showMessagePopup", "setupProfile", "createAttachments", "createComposer", "createSearchPalette", "setupLanguage", "localize"];

export default ts.config(
  { ignores: ["**/node_modules/**", ".venv/**", ".orca/**", "dist/**", "test-results/**", "coverage/**"] },
  js.configs.recommended,
  { files: ["**/*.{ts,tsx}"], extends: ts.configs.recommended },
  { files: ["tests/**/*.{js,ts}", "*.config.{mjs,ts}", "**/*.cjs"], languageOptions: { globals: globals.node } },
  {
    files: ["src/**/*.js", "src/**/*.html"],
    plugins: { html },
    languageOptions: {
      sourceType: "script",
      globals: globals.browser,
    },
  },
  { files: ["src/**/assets/*.js"], ignores: ["**/language.js"], languageOptions: { globals: { localize: "readonly" } } },
  { files: ["src/**/*.html"], languageOptions: { globals: Object.fromEntries(browserFunctions.map(name => [name, "readonly"])) } },
);
