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

test("browse and search sessions beyond the sidebar preview", async ({ page }) => {
  const url = process.env.AGENT_TEST_URL;
  if (!url) throw new Error("The demo server did not provide its local URL");
  const sessions = Array.from({length: 12}, (_, index) => ({
    id: crypto.randomUUID(), title: `Recent topic ${index + 1}`, pinned: false,
    updated_ms: Date.now() - index * 86400000,
  }));
  await page.route("**/sidebar", route => route.fulfill({ json: sessions }));
  const oldest = sessions[11];
  await page.route("**/" + oldest.id, route => route.fulfill({ json: [
    {kind: "user", data: oldest.title},
  ] }));
  await page.goto(url);
  await expect(page.locator("#recents .session-link")).toHaveCount(10);
  await page.getByRole("button", {name: "View all"}).click();
  const recents = page.getByRole("main", {name: "Recents"});
  await expect(recents.locator("time")).toHaveCount(12);
  await recents.getByRole("button", {name: "Search recent sessions"}).click();
  const query = recents.getByRole("searchbox");
  await query.fill("missing");
  await expect(recents.getByRole("status")).toHaveText("No matching sessions");
  await query.press("Escape");
  await expect(recents.locator("time")).toHaveCount(12);
  await recents.getByRole("button", {name: "Search recent sessions"}).click();
  await query.fill("TOPIC 12");
  await expect(recents.locator("time")).toHaveCount(1);
  await expect(recents.getByRole("button", {name: "Pin Recent topic 12"})).toBeVisible();
  await recents.getByRole("button", {name: /^Recent topic 12/}).click();
  await expect(page.locator("#chat article")).toContainText(oldest.title);
});
