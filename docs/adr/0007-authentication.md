# ADR 0007 — Authentication approach

- Status: accepted
- Date: 2026-12-18

## Context

The API must secure wallet, payment and admin operations. Users register and log in with a name and password. Admin credentials come from the environment. Tokens must carry user id and role with an expiry. Passwords must never be stored or logged in plain text. The existing code already had ad-hoc HMAC tokens and a shared `X-Admin-Token` guard; these did not provide real users, login, roles, or self-service registration.

## Options considered

| Option | Pros | Cons |
|---|---|---|
| **Argon2id password hashes + signed JWT Bearer tokens (chosen)** | Strong salted hashing; stateless tokens with id, role and expiry; works with Swagger OAuth2 password flow | Tokens cannot be revoked before expiry without extra state; secret rotation logs out all users |
| bcrypt hashes + JWT | Mature, widely available | Argon2id is the current recommended password hashing function and is memory-hard |
| Server-side sessions | Easy revocation | Needs shared session storage across four API workers; does not fit the stateless API style |

## Decision

- **Password hashing:** Argon2id through `argon2-cffi`. Every password gets a random per-password salt. Plain passwords are never stored, returned in responses, or logged. Login compares the supplied password against a dummy hash when the name does not exist, so unknown-name and wrong-password take similar time and return the same generic `401` message.
- **Token type:** JWT signed with HS256. The signing secret comes only from `JWT_SECRET`. The app refuses to start when the secret is missing, short, or a known default. The payload contains `sub` (user id, equal to the customer/wallet owner id), `role`, `iat`, `exp` and `iss`. Expiry comes from `TOKEN_EXPIRY_MINUTES` or the configured `auth.token_ttl_minutes`.
- **Login by name:** Login uses the account name (normalized case-insensitively), not an email or mobile. This matches the product requirement and keeps registration simple. Trade-off: names are not globally unique outside PayLink, a user can change their display name only through admin support, and case/whitespace normalization must be enforced by a unique `name_normalized` column. Mobile is unique too and is validated against the configured Egyptian pattern.
- **Roles:** New registrations always get the configured basic role (`basic`), and the request schema forbids extra fields such as `role`. Admin has role `admin`. Admin-only routes return `403` for normal users; protected routes return `401` for missing, invalid or expired tokens.
- **Lockout:** Failed logins are counted per normalized name and per client IP in `login_attempts`. Reaching the configured maximum locks the identifier for the configured minutes and returns `429`. A successful login clears the counters.
- **Admin seeding:** `ADMIN_NAME` and `ADMIN_PASSWORD` are required at startup. The app creates the admin user if it is missing, stores the password hashed, gives it a customer record and wallet, and updates the hash when `ADMIN_PASSWORD` changes. If either variable is missing, startup fails with a clear error. Registration rejects the admin name.
- **Public endpoints:** `POST /auth/register`, `POST /auth/login`, `GET /health`, `GET /ready`, internal biller callbacks, and dev docs. Repeated tokens are never placed in URLs.
- **Swagger:** OAuth2 password flow with `tokenUrl="/auth/login"` where the form `username` field is the user's account name. Public endpoints have no lock icon.

## Consequences

- Four API workers share the JWT secret and the database lockout table, so login and authorization work without sticky sessions.
- Changing `JWT_SECRET` invalidates all tokens.
- Biller callbacks stay public because external biller servers do not hold user tokens. They are marked `[Internal]` in OpenAPI. Signing callback requests per biller is a recommended future hardening step.
- Admin mobile numbers are null because the environment supplies only name and password.
