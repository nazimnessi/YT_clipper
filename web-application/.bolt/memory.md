# Project memory

## Product intent & audience

- **YT Clipper**: web app for YouTube clip automation (dashboard-style tool).
- Current phase: foundation — auth, protected routes, dashboard shell with placeholder "Jobs" page. Core clipper features not yet built.
- Audience: owner/internal users signing in via email/password; login-only (no sign-up; accounts are created manually by the owner in the Supabase dashboard).

## Brand personality & voice

- Modern, production-grade automation tool — sleek and technical, not playful.
- Dark theme throughout, including login and branded loading screens (avoids flash of wrong page during session restore).
- UI voice: friendly but concise error/help messages (wrong credentials, unconfirmed email, connection issues).

## Visual design & UX direction

- Stack: React + Vite + TypeScript, Tailwind CSS, shadcn/ui, lucide-react icons.
- Authenticated shell: left sidebar + top header. Sidebar holds nav (currently only "Jobs"); header/user menu shows signed-in email + logout.
- Shell designed to scale — future nav items (Clips, Channels, Settings) added as one-line entries.
- Forms: inline validation (email format, required password), inline errors, loading state on submit buttons.
- Full-page branded dark spinner while restoring session.
- Folder structure: pages, layout, auth context, shared components, single Supabase config module.

## Decisions, constraints & rationale

- Supabase is an **existing** project (ref `tjgnvozitcveygallbmn`); do not create or modify projects/tables. The newer `sb_publishable_...` public key style works like the classic anon key and is safe client-side. **Never expose secret/service-role keys in frontend code.**
- **Env/config gotcha (important):** the preview sandbox does not receive the hidden environment file, causing an uncaught error and blank preview. Public client-safe Supabase values were moved into the Vite build config so they're always available at build/run time; production build and type check pass after this fix.
- Auth: Supabase email/password, sessions persist and refresh automatically.
- Login-only confirmed — no sign-up flow; login page includes a note that accounts are created by the owner in Supabase.
- React Router is the only added package (per `.bolt/prompt` constraints on new deps).
- Route protection: unauthenticated users redirected to login; logged-in users hitting login go to dashboard; session checked on app start before rendering.
- Logout returns user to login page.
- Live sign-in untested from workspace; verify in preview.

## Open questions & assumptions

- Confirm whether the Supabase project has email/password auth enabled (assumed yes).
- Confirm standard project URL works (vs. custom domain).
- Assumed: Jobs page is a placeholder ("coming soon" empty state); nav expands later; no DB schema work on the frontend side yet.
- Verify the app initializes cleanly in preview after the Vite-config env fix (blank-page cause should be resolved; browser refresh may be needed).