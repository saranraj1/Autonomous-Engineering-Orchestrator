# Documentation System

## Principle

Documentation is an engineering artifact.

It should describe the implementation that actually exists, not the implementation the agent intended to build.

## Documentation classes

Depending on project maturity:

- README;
- architecture;
- API reference;
- configuration;
- environment variables;
- development guide;
- testing guide;
- deployment guide;
- troubleshooting;
- security;
- contributing;
- changelog;
- ADRs.

## Applicability

Do not force every document on every project.

The planner determines which artifacts are required.

## Documentation generation

Prefer:

```text
implementation
  -> inspect
  -> generate/update documentation
  -> validate
```

rather than:

```text
prompt
  -> guess documentation
```

## Validation

Validate:

- commands;
- file paths;
- APIs;
- configuration;
- environment variables;
- examples;
- deployment instructions.

## Executable documentation

For setup/run instructions:

```text
extract command
  -> run in sandbox
  -> capture result
  -> repair documentation if invalid
```

## API consistency

Compare documented endpoints/configuration against the actual application surface.

## Fresh-agent test

For higher maturity projects:

```text
fresh agent
  + repository
  + documentation
  -> attempt setup and documented workflow
```

If the fresh agent cannot complete the workflow using the documentation, create a documentation defect.

This is not an MVP requirement.
