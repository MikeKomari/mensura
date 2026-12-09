import { expect, test } from "@playwright/test";

test("a blocked comparison explains itself, and a label is saved once", async ({ page, request }) => {
  const consoleErrors: string[] = [];
  page.on("pageerror", (e) => consoleErrors.push(e.message));

  // Comparisons list: verdict first.
  await page.goto("/");
  await expect(page.getByRole("heading", { level: 1, name: "Comparisons" })).toBeVisible();
  const row = page.getByRole("row").filter({ hasText: "Blocked" });
  await expect(row).toHaveCount(1);
  await row.getByRole("link").click();

  // Comparison page: verdict banner, the reason, and the uncalibrated-judge notice.
  await expect(page.getByTestId("verdict")).toContainText("BLOCKED");
  await expect(page.getByText("Judge not calibrated, not used for blocking.")).toBeVisible();
  await expect(page.getByRole("heading", { name: "Why" })).toBeVisible();
  await expect(page.getByText(/critical case\(s\) failed: lost-2/)).toBeVisible();

  // Filter to cases that got worse, then open the side-by-side answers.
  await page.getByRole("button", { name: "Got worse" }).click();
  const cases = page.getByTestId("cases");
  await expect(cases.getByRole("row")).toHaveCount(2); // header + lost-2
  await expect(cases).toContainText("lost-2");
  await cases.getByRole("button", { name: "Show answers" }).click();
  await expect(page.getByText(/expected lost_card/).first()).toBeVisible();

  // Labelling: blind answer, save one label, counter moves on.
  await page.getByRole("link", { name: "Labelling" }).click();
  await expect(page.getByTestId("calibration")).toContainText("0 of at least 50 labels");
  await page.getByPlaceholder("Shown next to your labels").fill("E2E Tester");
  const before = await page.getByTestId("answer").textContent();
  await page.getByRole("button", { name: /Good \(pass\)/ }).click();
  await expect(page.getByTestId("calibration")).toContainText("1 of at least 50 labels");
  await expect(page.getByTestId("answer")).not.toHaveText(before ?? "");

  const cal = await (await request.get("/api/calibration?suite=cards&rubric=reply")).json();
  expect(cal.label_count).toBe(1);
  expect(cal.status).toBe("not_enough_labels");

  // The other pages load.
  await page.getByRole("link", { name: "Runs" }).click();
  await expect(page.getByText("router@v2")).toBeVisible();
  await page.getByRole("link", { name: "Noise" }).click();
  await expect(page.getByText("No measurements yet")).toBeVisible();
  await page.getByRole("link", { name: "Suites" }).click();
  await page.getByRole("link", { name: "cards" }).click();
  await expect(page.getByRole("heading", { level: 1, name: "cards" })).toBeVisible();

  expect(consoleErrors).toEqual([]);
});

test("a write from another site is refused", async ({ request }) => {
  const res = await request.put(`/api/labels/${crypto.randomUUID()}`, {
    headers: { Origin: "http://evil.example", "Content-Type": "application/json" },
    data: {},
  });
  expect(res.status()).toBe(403);
});
