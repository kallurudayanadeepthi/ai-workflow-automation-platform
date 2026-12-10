# Dashboard (frontend)

React 19 + TypeScript + Vite. No UI or router libraries: plain CSS and hash navigation, so every screen is easy to read.

```powershell
npm install
npm run dev      # http://localhost:5173 (start the backend first: python run.py)
npm run build    # type check + production build
npm run lint     # oxlint
```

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

The screens hide what a role cannot do, but the backend checks every permission itself. See the repository README (*Dashboard*) for the walkthrough.
