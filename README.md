# travelingFox — Pune place discovery

React/JavaScript frontend, FastAPI backend, and the existing PostgreSQL `travelingFox` database. Source POI datasets remain in `data/`; the application and migrations do not recreate or replace the database.

## Firebase Authentication

Signup, sign-in, sign-out, email verification/resend, password reset, and session persistence use Firebase Authentication's JavaScript SDK. FastAPI validates signed Firebase ID tokens for profile/session establishment, then issues a five-day HttpOnly, SameSite=Strict Firebase session cookie. Protected endpoints verify that cookie (including revocation) and require its signed `email_verified` claim. A client-supplied verification flag is never trusted. Set `SESSION_COOKIE_SECURE=true` for HTTPS deployments; local HTTP uses `false`.

`POST /api/auth/profile` maps a verified Firebase UID to one PostgreSQL profile. It first looks up the UID, then can link a verified Firebase email to its existing non-demo profile. This preserves existing trips, saved places, preferences, friendships, visits, and likes. Legacy password hashes cannot be imported into Firebase; existing users must create/sign in to a Firebase account with the same email and verify it before their existing profile is linked. Old profile verification flags are not considered proof of identity.

The already configured Firebase project is `travellingfox-509ed`. Its web config is held in ignored `frontend/.env.local`; the Admin service-account file stays outside the repository and is referenced from ignored `backend/.env`. Never commit these local files or paste service-account JSON into chat.

### Firebase Console setup

1. Enable **Authentication → Sign-in method → Email/Password**.
2. Add `localhost` and `127.0.0.1` to **Authentication → Settings → Authorized domains** for local development. Add your production domain before deployment.
3. Review the verification and password-reset email templates under **Authentication → Templates**.
4. Keep `FIREBASE_PROJECT_ID` and `FIREBASE_SERVICE_ACCOUNT_FILE` in `backend/.env`. On Google Cloud, use Application Default Credentials instead of a downloaded key.
5. Keep Firebase web settings in `frontend/.env.local` using the `VITE_FIREBASE_*` variables in `frontend/.env.example`. The web API key is public app configuration; the Admin key is private.

Firebase's default action handler completes verification/reset links. This app returns to the authorized app origin after those actions. Firebase quotas and sender behavior depend on project settings; see [Firebase email sending limits](https://firebase.google.com/docs/auth/limits) and [authorized action URLs](https://firebase.google.com/docs/auth/web/passing-state).

## Database and backend setup

The app uses the pre-existing database at `127.0.0.1:5433/travelingFox` by default. Configure its existing password in `backend/.env`. Environment variables override that file; a `DATABASE_URL` takes precedence over `PGHOST`, `PGPORT`, `PGDATABASE`, `PGUSER`, and `PGPASSWORD`. The backend loads `backend/.env` by absolute source path. It never logs the database URL or password. `GET /api/health/config` reports only whether a password is present and the source of the setting.

From PowerShell:

```powershell
cd backend
Copy-Item .env.example .env # only if backend/.env does not already exist
# Set the existing PostgreSQL password and Firebase Admin settings in backend/.env
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
python migrate.py
uvicorn app.main:app --reload --port 8000
```

Migrations are additive and transactional. They require the existing `public.places(id)` table. Migration 004 adds nullable `public.users.firebase_uid` and a unique partial index. Legacy `auth_sessions` and `email_verification_tokens` tables are retained; no table or account is dropped. Migration 001 handles image metadata; 002 adds the social/trip tables; 003 adds legacy email-verification state; 007 adds follows, reactions, and uploaded route-photo metadata; 008 adds the confirmed road geometry and metrics; 009 records the default rights status for uploaded route photos; 010 adds per-leg journey data.

The live database inspected for this work has 2,326 places and one non-demo legacy profile with no Firebase UID. Migration 004 was applied without modifying any user or POI rows.

## Frontend setup

`frontend/.env.local` should contain `VITE_API_BASE_URL=http://localhost:8000` and the Firebase web config. Then:

```powershell
cd frontend
npm install
npm run dev -- --port 5174
```

If Firebase environment values change, restart Vite. Local authorized origins currently include both `http://localhost:5174` and `http://127.0.0.1:5174`.

## Local signup and verification test

1. Start FastAPI on port 8000 and Vite on port 5174.
2. Choose **Create an account**, enter an email you can access, a name, and a password of at least 12 characters.
3. travelingFox calls Firebase to create the account and request its built-in verification email. The pending screen says the provider accepted the request only after Firebase's SDK call succeeds. Check inbox and spam.
4. Open Firebase's verification link. Return to the app and choose **I verified my email — continue**. The app reloads the Firebase user, obtains a refreshed ID token, and asks FastAPI to create or link the profile.
5. For an existing PostgreSQL profile, use the same email. Once Firebase confirms that email, the existing row is linked and its app data remains attached.
6. For an unverified account, choose **Resend verification email**. For password recovery, enter the email on the sign-in form and choose **Forgot password?**.

No real email was sent as part of code verification. Firebase's SDK, backend token guards, profile mapping, and app build were checked with tests/mocks; inbox delivery must be tested by using the signup flow above.

## Features

- Personalized Explore results, search, category/tag filtering, saved places, visit logging, and Google Maps links from stored coordinates.
- Friends search and request/accept/reject; feed includes accepted friends' trips and clearly labelled public demo trips.
- A separate **Routes** feed for community itineraries. Users can follow/unfollow real members, share public or follower-only routes, react with heart/fire/clap, and attach up to 8 JPEG/PNG/WebP photos (8 MB each). Photos are served through authenticated endpoints and credited to their uploader; following-only route and photo access is checked by FastAPI.
- The navigation is ordered Explore → Routes → Route Planner → Saved → Profile → Discover. Profile shows the user's route posts, followers/following, editable account name, and visited places; the full trip list is available from Profile.
- Custom routes capture each adjacent leg's origin, destination, transport mode, fare, and optional notes (for example, Upper Depot → Swargate by auto ₹20, then Swargate → Shivajinagar by bus ₹20). Total transport estimate is the sum of leg fares; users can reopen Modify Route and update the route and leg details after travel.
- Publishing requires two real places from `public.places`, valid coordinates, and a fresh successful OSRM route calculation. The ordered route geometry, distance, and duration are saved with the post; approximate transport mode/cost and any reported actual cost are shown in the route feed. The feed starts empty until real users publish routes; no sample community posts are fabricated.
- Planned trips with ordered stops, likes, and private route saving. Planned stops do not create visit records.
- Road route preview with optional stops and nearby POIs from real place records.
- PMPML single-ticket fare estimates from published fare stages, using each OSRM road leg as a clearly labelled distance proxy; saves the estimate, any actual transport cost, other costs, and a Wishlist / Planned / Completed status with each trip.
- Place images appear only when a primary image is verified and has a verification timestamp. Missing photos use a category placeholder.
- Preserved `data/processed/pune_places_cleaned.geojson` contains 2,326 named places. Image references are not treated as photos until resolved and verified.

## Tests

```powershell
cd backend
python -m pytest -q
cd ..\frontend
npm test
npm run build
```

Backend checks cover Firebase Admin token validation/revocation, verified-email guards, profile mapping without duplicate accounts, additive migration behavior, onboarding, social access, trip stop ordering, routing, geometry, and dataset references. Frontend checks cover map URL formatting and the production build. Tests use mocks for Firebase; they do not prove inbox delivery.

## Current limits

The Firebase flow has not been exercised with a new signup and a real inbox in this test run. Complete that manual check using the steps above. The existing user's legacy password cannot be migrated, but their PostgreSQL profile and related data remain available for verified same-email linking. The source dataset has no verified photos yet; Commons/Wikidata references still require resolution and place-level image/license checks. The default OSRM endpoint is intended for development; configure an appropriate routing provider for production.

## Transport fare estimates

Bus routes and schedules are loaded from [`data/raw/pmpml_gtfs_compat.zip`](data/raw/pmpml_gtfs_compat.zip), a community-generated PMPML feed from [croyla/pmpml-gtfs](https://github.com/croyla/pmpml-gtfs). Its GTFS validity range is 2026-11-14 through 2027-05-13. The router searches scheduled connections, allows a five-minute transfer buffer and up to 1.2 km walking connectors, and computes fare per bus ride from the 11-stage PMPML distance bands. The feed contains no GTFS fare files, so the fare matrix comes from the published 2025 PMPML fare chart, not directly from GTFS. It has timetables but no real-time vehicle positions; update the feed when its validity period expires. A bus estimate is withheld if no feasible scheduled journey is found.

Metered auto estimates use ₹30 for the first 1.5 km and ₹20 per additional kilometre, with an optional 25% surcharge for 12:00 am–5:00 am. Metered taxi uses ₹37 for the first 1.5 km and ₹25 per additional kilometre. Both calculations use OSRM driving distance and are regulated meter estimates, not app-based Uber/Ola quotes; extra charges and meter recalibration may change the paid amount. The custom amount remains available for a quote from another provider.

Community route photos are stored as files under `backend/uploads/trip-photos/`, with ownership, content type, attribution, caption, and an **All rights reserved** default in PostgreSQL. Back up this directory together with the database. Use a persistent private object store for multi-instance or production deployment; do not expose this directory as a public static mount.

Uber Guest Rides exposes a trip-estimates endpoint, but production access requires Uber approval and the `guests.trips` scope. Uber's current API terms prohibit displaying Uber data alongside competing transport data without written permission, so the app does not request or display Uber prices. Rapido is not integrated. To pursue Uber access, sign in at the Uber Developer Dashboard, create an app, request the Guest Rides product and `guests.trips` scope, and obtain Uber's written approval for the intended fare-display use. Keep any client ID and secret in `backend/.env`, never in Vite variables; do not configure production calls until that approval is granted.
