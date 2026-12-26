import { expect, test, type Browser, type Page } from "@playwright/test";

import { MOCK_CONFIG_NAME, MOCK_MODEL } from "./global-setup";

type Persona = "Oren" | "Morgan" | "Avery" | "Fiona" | "Aditi";

async function signIn(browser: Browser, persona: Persona): Promise<Page> {
  const page = await (await browser.newContext()).newPage();
  await page.goto("/login");
  await page.getByRole("button", { name: new RegExp(`^${persona} ·`) }).click();
  await page.waitForURL((u) => !u.pathname.startsWith("/login"));
  return page;
}

async function startMockRun(page: Page): Promise<string> {
  await page.goto("/runs");
  await page.getByPlaceholder(/Ask about operations/).fill(`[e2e] HL7 interface backlog at AZ-HOS01 (${Date.now()})`);
  await page.getByRole("combobox", { name: "Model" }).click();
  await page.getByRole("option", { name: `${MOCK_CONFIG_NAME} · ${MOCK_MODEL}` }).click();
  await page.getByRole("button", { name: "Run agents" }).click();
  await page.waitForURL(/\/runs\/[0-9a-f-]{36}$/);
  await expect(page.getByText("Awaiting approval").filter({ visible: true }).first()).toBeVisible();
  return page.url().split("/").pop()!;
}

test("navigation is role-aware", async ({ browser }) => {
  const oren = await signIn(browser, "Oren");
  await expect(oren).toHaveURL(/\/runs$/);
  await expect(oren.getByRole("link", { name: "Agent runs" })).toBeVisible();
  await expect(oren.getByRole("link", { name: "Audit trail" })).toHaveCount(0);

  const aditi = await signIn(browser, "Aditi");
  await expect(aditi).not.toHaveURL(/\/runs/);
  await expect(aditi.getByRole("link", { name: "Audit trail" })).toBeVisible();
  await expect(aditi.getByRole("link", { name: "Agent runs" })).toHaveCount(0);
});

test("consequential action waits for a second person's approval, then executes", async ({ browser }) => {
  const oren = await signIn(browser, "Oren");
  const runId = await startMockRun(oren);

  await oren.goto(`/approvals?run=${runId}`);
  await expect(oren.getByText(/Separation of duties/)).toBeVisible();
  await expect(oren.getByRole("button", { name: /Approve/ })).toHaveCount(0);

  const morgan = await signIn(browser, "Morgan");
  await morgan.goto(`/approvals?run=${runId}`);
  await expect(morgan.getByText(/HL7 interface queue depth is abnormal/).first()).toBeVisible();
  await morgan.getByLabel("Decision note").fill("E2E: confirmed with on-call");
  await morgan.getByRole("button", { name: /Approve & execute/ }).click();
  await expect(morgan.getByRole("button", { name: /Approve & execute/ })).toHaveCount(0);

  await oren.goto(`/runs/${runId}`);
  await expect(oren.getByText("Succeeded").filter({ visible: true }).first()).toBeVisible();
  await expect(oren.getByText(/Opened TKT\d{7}/).first()).toBeVisible();

  const aditi = await signIn(browser, "Aditi");
  await aditi.goto(`/audit?run_id=${runId}`);
  await expect(aditi.getByText("Hash chain intact")).toBeVisible();
  for (const action of ["approval.requested", "approval.decision", "tool.executed", "agent.run_finished"]) {
    await expect(aditi.getByText(action, { exact: true })).toBeVisible();
  }
});

test("rejected action is never executed", async ({ browser }) => {
  const oren = await signIn(browser, "Oren");
  const runId = await startMockRun(oren);

  const morgan = await signIn(browser, "Morgan");
  await morgan.goto(`/approvals?run=${runId}`);
  await morgan.getByLabel("Decision note").fill("E2E: duplicate of an existing ticket");
  await morgan.getByRole("button", { name: "Reject" }).click();
  await expect(morgan.getByRole("button", { name: "Reject" })).toHaveCount(0);

  await oren.goto(`/runs/${runId}`);
  await expect(oren.getByText("Succeeded").filter({ visible: true }).first()).toBeVisible();
  await expect(oren.getByText(/did not approve/).first()).toBeVisible();
  await expect(oren.getByText(/Opened TKT\d{7}/)).toHaveCount(0);
});
