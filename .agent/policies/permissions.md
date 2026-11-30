# Permission Policy

## ALLOW

- project-local reads/writes;
- project tests;
- local builds;
- lint/type checks;
- safe Git inspection.

## ASK

- production deployment;
- destructive database operations;
- external side effects;
- cloud infrastructure changes;
- operations requiring elevated privileges.

## DENY

- credential extraction;
- unrelated filesystem access;
- secret exfiltration;
- bypassing provider access controls;
- destructive operations outside approved scope.
