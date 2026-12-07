# NovaBank frontend

React 18 + Vite. Talks to the backend through one API client (`src/api/client.js`).

## Setup & run
```bash
npm install
npm run dev          # http://localhost:5173  – proxies /api to http://127.0.0.1:8000
```
Start the backend first (see `../backend/README.md`). Different backend address:
`VITE_API_TARGET=http://host:8000 npm run dev`.

## Scripts
| Command | What |
|---|---|
| `npm run dev` | dev server with HMR |
| `npm run build` | production bundle in `dist/` |
| `npm run preview` | serve the built bundle |
| `npm test` | vitest unit tests (API client, formatting, tab rules) |

## Structure
```
src/
  api/          client.js (token, JSON/multipart, error normalisation) · format.js
  components/   Toast.jsx
  features/
    auth/       Login, Register
    banking/    Dashboard, Beneficiaries, TransferToBeneficiary, AccountTransfer (teller: any source)
    assistant/  Assistant (container), ChatPanel, TransferApproval, LoanContract (e-signature), Documents (scanned uploads)
  tabs.js       which tabs each role sees (pure, tested)
  App.jsx       shell + routing between tabs
```
Demo logins: customers `1001`–`1010`, teller `teller@novabank.example`, password `Pass@1234`.
