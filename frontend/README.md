# AKASH AUTH frontend

Next.js 15 + TypeScript + Tailwind CSS v4 UI for AKASH AUTH.

## Run

```bash
npm install
cp .env.example .env.local
npm run dev
```

Default API target: `http://localhost:8000`. Set `NEXT_PUBLIC_API_URL` to change it.

## Verify

```bash
npm run typecheck
npm run build
```

The UI has exactly two sections: Applications and Create Key. Admin login uses the account created by `backend/bootstrap_admin.py`.
