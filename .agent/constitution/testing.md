# Testing Rules

1. Run relevant existing tests before declaring a change complete.
2. Add regression coverage for bug fixes when practical.
3. Do not weaken tests merely to obtain a passing result.
4. Investigate unexpected test deletions or broad test changes.
5. Prefer deterministic checks.
6. Run the narrowest relevant tests first, then broader verification.
7. Record verification results.
8. Treat repeated identical failures as a signal to stop retrying.
9. For critical behavior, prefer independent acceptance tests.
10. Never fabricate test results.
