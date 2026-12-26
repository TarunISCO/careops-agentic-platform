import { loadEnvConfig } from "@next/env";

export const MOCK_CONFIG_NAME = "E2E mock";
export const MOCK_MODEL = "e2e-mock";

// Ensures the requesting persona has a model config pointing at the mock Ollama server.
export default async function globalSetup() {
  loadEnvConfig(process.cwd());
  const api = process.env.CAREOPS_API_URL ?? "http://127.0.0.1:8000/api/v1";
  const password = process.env.DEMO_PASSWORD;
  if (!password) throw new Error("DEMO_PASSWORD must be set (apps/web/.env.local) to run e2e tests");

  const login = await fetch(`${api}/auth/login`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ email: "opsengineer@careops.local", password }),
  });
  if (!login.ok) throw new Error(`API login failed (${login.status}); is the API running at ${api}?`);
  const { access_token } = (await login.json()) as { access_token: string };
  const headers = { Authorization: `Bearer ${access_token}`, "Content-Type": "application/json" };

  const configs = (await (await fetch(`${api}/llm/configs`, { headers })).json()) as { name: string }[];
  if (configs.some((c) => c.name === MOCK_CONFIG_NAME)) return;

  const created = await fetch(`${api}/llm/configs`, {
    method: "POST",
    headers,
    body: JSON.stringify({
      name: MOCK_CONFIG_NAME,
      provider: "ollama",
      model: MOCK_MODEL,
      api_base: `http://127.0.0.1:${process.env.MOCK_OLLAMA_PORT ?? 11555}`,
    }),
  });
  if (!created.ok) throw new Error(`Creating mock model config failed: ${created.status} ${await created.text()}`);
}
