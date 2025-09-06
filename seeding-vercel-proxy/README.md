# Seeding Fetch Proxy (Vercel)

Minimal CORS-safe proxy for rally seeding lists.

## Endpoints
- `/api/health` — Health check
- `/api/hosts` — Allowed hosts
- `/api/fetch?url=<ABSOLUTE_URL>` — Proxies PDF/HTML (25MB cap)

## Deploy (Drag & Drop)
1. Go to https://vercel.com/new
2. Click **Add New… → Project**.
3. Choose **Import Git Repository** → then click **Import Third-Party Git Repository** → Cancel (we'll use drag-and-drop).
4. Drag this entire folder into the page (or click **Upload** and select the folder).
5. Click **Deploy**.

Your proxy URL will be: `https://<your-app>.vercel.app/api/fetch`

Use it inside the browser app’s **Proxy URL** field.
