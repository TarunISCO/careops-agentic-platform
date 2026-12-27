# CareOps Copilot: web

Next.js 16 app (App Router) acting as a backend-for-frontend: the browser only talks to this app, which
calls the API server-side (`CAREOPS_API_URL`) with the session held in httpOnly cookies.

```powershell
Copy-Item .env.example .env.local
npm ci
npm run dev          # http://localhost:3000
npm run test:e2e     # Playwright, see e2e/README.md
```

See the [root README](../../README.md) for the full setup.
