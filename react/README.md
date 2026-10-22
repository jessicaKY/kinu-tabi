# KINU TABI React frontend

Vite / React / TypeScript / Tailwind. Build: npm ci && npm run build. Output: dist.

Set VITE_API_BASE_URL=/ for the same-origin Vercel /api proxy to the approved Taipei AWS test backend. Configure Firebase public web settings and TapPay Sandbox public SDK settings only. Never upload service-account files, Partner Keys, SMTP passwords, member tokens or private photos.

Current test backend: HTTPS, private RDS, verified member quote/hold/cancel, Sandbox booking/email/QR and uncaptured refund. Production acquiring, cloud AI/MCP and complete operational acceptance remain pending.

Original prototype remains in ../web and in Git history.
