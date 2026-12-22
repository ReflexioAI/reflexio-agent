import js from "@eslint/js";
import html from "eslint-plugin-html";
import globals from "globals";

const browserFunctions = ["createVoiceService", "createReplyActions", "legacyPhrase", "copyChatText", "renderForecast", "showMessagePopup", "setupProfile", "devicePosition", "createAttachments", "createComposer", "setupModels", "createSearchPalette", "createChatFind", "setupShortcuts", "createDashboard", "setupLanguage", "localize", "isInterfaceLanguage", "interfaceLanguageNames"];

export default [
  { ignores: ["**/node_modules/**", ".venv/**", ".orca/**", "dist/**", "test-results/**", "coverage/**"] },
  js.configs.recommended,
  { files: ["tests/**/*.js", "*.config.mjs", "**/*.cjs"], languageOptions: { globals: globals.node } },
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
];
