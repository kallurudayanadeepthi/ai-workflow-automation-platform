# Dashboard (frontend)

React 19 + TypeScript + Vite. No UI or router libraries: plain CSS and hash navigation, so every screen is easy to read.

```powershell
npm install
npm run dev      # http://localhost:5173 (start the backend first: python run.py)
npm run build    # type check + production build
npm run lint     # oxlint
npm test         # unit and component tests (Vitest), about 5 seconds
npm run test:e2e # browser tests (Playwright), about 15 seconds
npm run screenshots # documentation pictures in ../docs/images (real model, one AI request)
npm run video    # captioned demo video of the refund workflow (real model, one AI request), about 2 minutes
```

Tests sit next to the code they test (`*.test.ts`, `*.test.tsx`). They render screens in a simulated browser (jsdom) with React Testing Library and click and type like a person. The backend is replaced by a fake (`src/test/fakeApi.ts`): each test says what the API answers and checks what the dashboard sent, so no server or AI is needed. Sample answers are in `src/test/fixtures.ts`.

### Browser tests (end to end)

`e2e/` holds three "golden path" demos that run in a real Chromium against a real backend: a refund that waits for a supervisor and is paid only once even when approved twice; an employee who can check their own pay but not a colleague's; and a manipulation attempt that plans nothing. `playwright.config.ts` starts its own backend (port 8100) and dashboard (port 5180) and stops them afterwards, so your dev servers and the PostgreSQL demo data are never touched.

That backend runs with `LLM_MODE=scripted`: instead of calling Groq, it answers the dashboard's example requests from a fixed script (`backend/app/llm/scripted.py`) and refuses anything else. This keeps the tests fast, free and repeatable, and needs no API key. It is off by default and logs a loud warning when on; never use it outside tests. The real model is tested by the evaluation sets (`backend/evals/`).

One-time setup (Chromium takes about 750 MB, so here it goes on D:; any folder works):

```cmd
setx PLAYWRIGHT_BROWSERS_PATH D:\playwright-browsers
```

Open a new terminal (so `setx` takes effect), then `npx playwright install chromium`. If your backend uses a virtualenv, set `E2E_PYTHON` to its `python`. After a failure, `npx playwright show-trace test-results/<test>/trace.zip` replays it step by step.

The API address defaults to `http://127.0.0.1:8000`; set `VITE_API_BASE_URL` to change it.

## Where things are

| Path | Contents |
| --- | --- |
| `src/api/client.ts` | The only code that calls the backend: adds the demo token, turns errors into readable messages |
| `src/api/types.ts` | The backend's JSON shapes (mirror the Pydantic models) |
| `src/session/` | Demo sign-in: the token (kept in `localStorage`) and `GET /me` |
| `src/router.ts` | `#/new`, `#/runs`, `#/runs/<run_id>`, `#/approvals` |
| `src/pages/` | One file per screen |
| `src/components/` | Pieces shared by screens (plan view, status badges, ...) |
| `src/format.ts`, `src/examples.ts` | Labels and formatting; one-click example requests per role |
| `src/test/` | Test setup, the fake API and sample answers |
| `e2e/`, `playwright.config.ts` | Browser tests and the servers they start |
| `video/`, `playwright.video.config.ts` | The captioned refund demo video. Playwright records `.webm` into `test-results/video/`; `docs/media/refund-demo.mp4` is that recording converted with ffmpeg (`-ss 1.7 -c:v libx264 -crf 24 -pix_fmt yuv420p -movflags +faststart -an`) |
| `screenshots/`, `playwright.screenshots.config.ts` | The refund use case, captured for the documentation. Uses the real model, so the pictures show real plans, times and token counts; `SCREENSHOTS_LLM=scripted` is a free dry run that saves to `test-results/` instead |

The screens hide what a role cannot do, but the backend checks every permission itself. See [the dashboard and API walkthrough](../docs/api-walkthrough.md) for each screen.
