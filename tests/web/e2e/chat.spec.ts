import { expect, test } from "@playwright/test";

test("send a message through the shared desktop and web chat", async ({ page }) => {
  const url = process.env.AGENT_TEST_URL;
  if (!url) throw new Error("The demo server did not provide its local URL");
  await page.goto(url);
  await page.getByLabel("Message", { exact: true }).fill("Hello from Playwright");
  await page.getByRole("button", { name: "Send", exact: true }).click();
  await expect(page.getByText("Offline demo: Hello from Playwright", { exact: true })).toBeVisible();
});
