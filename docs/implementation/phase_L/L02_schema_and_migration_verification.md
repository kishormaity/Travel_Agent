# L02 schema and migration verification

## Applied scope

Approved l001 follows f001. See L01 for the full schema and app/database/migrations/versions/l001_sandbox.py for the implementation. No existing table was modified. The backend readiness probe now requires l001 and checks the six tables. A future installation must apply alembic upgrade head before starting the updated backend. No hosted migration was run.

Both isolated servers upgraded from empty schemas, downgraded to f001 and upgraded back to l001. The test verified zero then six sandbox tables. The existing base downgrade and missing-schema startup checks passed. A populated downgrade was refused and the receipt survived. Deletes against four immutable tables were rejected. Database log excerpts, installer checksums and test identities accompany the archive.

Initial installer build 1 hashes differed from the pinned build 4 hashes. Those binaries were never extracted. The replacement Windows x64 build 4 files matched the archived EDB checksums. Both servers bound only to 127.0.0.1 with disposable SCRAM credentials. PostgreSQL 17.12 used port 55483 and 18.7 used 55484. No production database, dependency upgrade or cloud migration.
