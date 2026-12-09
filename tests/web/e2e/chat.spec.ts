import { expect, test } from "@playwright/test";

test("send a message through the shared desktop and web chat", async ({ page }) => {
  const url = process.env.AGENT_TEST_URL;
  if (!url) throw new Error("The demo server did not provide its local URL");
  await page.goto(url);
  const draft = page.getByLabel("Message", { exact: true });
  const composer = page.locator("#chat form");
  await page.getByRole("button", { name: "New chat", exact: true }).focus();
  const idleBorder = await composer.evaluate(form => getComputedStyle(form).borderColor);
  await composer.click({ position: { x: 12, y: 12 } });
  await expect(draft).toBeFocused();
  await expect(composer).toHaveCSS("border-color", idleBorder);
  await expect(draft).toHaveCSS("outline-style", "none");
  await page.keyboard.type("Hello from Playwright");
  await page.getByRole("button", { name: "Send", exact: true }).click();
  await expect(page.getByText("Offline demo: Hello from Playwright", { exact: true })).toBeVisible();
});
