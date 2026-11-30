# Job Agent: frontend

Next.js (App Router, JavaScript, Tailwind). Talks to the FastAPI backend.

```bash
npm install
cp .env.example .env.local   # optional: NEXT_PUBLIC_API_URL (default http://localhost:8000)
npm run dev                  # http://localhost:3000
npm run build                # production build check
```

- `app/page.js`: dashboard (counts, scrape / draft / send buttons, DRY RUN badge)
- `app/jobs/page.js`: jobs table with status tabs and pagination
- `app/jobs/[id]/page.js`: post | V1 | review + editable V2
- `app/tracker/page.js`: applications and follow-ups
- `lib/api.js`: fetch wrapper; `components/`: small reusable pieces
