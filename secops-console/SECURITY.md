# Security

## Reporting a problem

Report vulnerabilities privately through **Security → Report a vulnerability** on the GitHub
repository, if it is enabled, or directly to the repository owner. Do not open a public issue.
Include the steps to reproduce and the impact you expect. Please allow time for a fix before
you publish details. Test only against your own installation.

## What is protected

The most valuable things are the audit log's integrity, user credentials, and the asset,
finding, and incident records. The design assumes an attacker may be an outsider, a signed-in
user of any role, or someone with access to the database but not to the app's environment.

## Threat model

| Threat | Example | Controls |
|---|---|---|
| **S**poofing | Password guessing, stolen session | argon2id; lockout after 5 failures in 15 minutes, shared by passwords and MFA codes; per-address rate limits; single-use TOTP codes, mandatory for admins and auditors; HttpOnly, SameSite=Strict cookies; new session at each sign-in step; 30-minute idle and 8-hour absolute limits |
| **T**ampering | Editing or removing audit entries | Triggers reject update, delete, and truncate for every role; the app's database role has only SELECT and INSERT, and the app refuses to start on PostgreSQL otherwise; hash chain; signed latest-entry record |
| **R**epudiation | "I did not do that" | Changes and their audit entries commit in one transaction; denied requests, exports, and audit views are recorded; accounts are never erased |
| **I**nformation disclosure | Secrets in logs, account discovery | Redaction filter; database parameters hidden from errors; generic error pages with a request ID; same answer for unknown, locked, and disabled accounts; MFA secrets encrypted; session and setup tokens stored only as hashes; client addresses shortened or hashed |
| **D**enial of service | Login floods, expensive hashing | Rate limits, password length cap, bounded pages and fields |
| **E**levation of privilege | Auditor writes data, forged forms | One permission table; startup fails if any route lacks a declared permission; role read from the database on every request; CSRF tokens on every state change; Content-Security-Policy without inline scripts; last active admin cannot be removed |

## How tampering is detected

Each entry's hash covers its fields and the previous entry's hash, so an edit or a gap breaks the
chain at an exact ID. A chain alone cannot show that entries were cut from its end. For that, the
app keeps the newest entry's ID and hash in `audit_anchor`, signed with `AUDIT_ANCHOR_KEY`, which
the database never holds. If the signature is ever invalid, the app keeps recording but never signs
again, so later activity cannot hide the damage.

## Known limitations

- **Whoever controls the app can forge entries.** With both the database owner's password and
  `AUDIT_ANCHOR_KEY`, someone can rewrite the log. Only a copy elsewhere, such as shipped logs or
  saved exports, reveals that.
- **An old database backup can pass verification**, because its signature was valid when it was
  made. Compare the newest entry with shipped logs after any restore.
- **A rewritten log is reported at a later ID.** If someone recomputes every hash from an edited
  entry onward, the mismatch shows at the newest entry, not at the edited one.
- **Audit entries do not hold old and new values.** A role change shows who, whom, and when, but
  not which role was given.
- **There is no password or MFA reset.** Someone who loses their authenticator needs a new account.
  If the only admin loses theirs, no one can manage users. Keep at least two admins.
- **Lockout can be used against a user.** Anyone who knows an email can keep that account locked by
  failing on purpose.
- **Requests stopped by the rate limit are in the app's log, not the audit log**, so a flood cannot
  fill the audit log. Requests without a session are treated the same way.
- **The breached-password check fails open.** If the service is unreachable, the password is
  accepted and a warning is logged.
- **Changing `SECRET_KEY` makes stored MFA secrets unreadable**, so treat it as permanent.
- **Exports are built in memory.** Filter by date once the log is very large.
- **SQLite has no separate database role**, so use it only for development.

This code has automated tests but has not had an independent security review or penetration test.
