# Programming conventions

Apply these conventions when adding or changing code. Start with the nearest maintained example in
the same package and follow the [repository guide](../../AGENTS.md) for architectural boundaries.
Keep behavior changes and formatting changes scoped to the feature.

## Shared conventions

- Name things with existing WhereHouse terms. Use `Workspace` for internal access and data scope.
  Keep existing public field names, IDs, and operation versions compatible with their callers.
- Put reusable rules where their data and transaction are owned. At transport boundaries, validate
  external input, authorize access, call the capability, and map its result to the public contract.
- Use existing abstractions when they already own the behavior. Introduce an interface at a real
  boundary, such as device discovery, storage, or another external service.
- Keep errors actionable at the caller. Distinguish an empty successful result from a dependency
  failure. Give external operations a bounded wait and clean up work when the caller cancels.
- Use [the repository formatter](formatting.md) for layout and the affected package's existing
  checks for linting and types. Keep unrelated files out of formatting changes.

## Python

- Use `snake_case` for files, functions and fields, `PascalCase` for classes, and type public
  function signatures and dependency interfaces. Preserve wire naming in the HTTP adapter.
- Keep FastAPI and request/response models at the transport boundary. Pass typed inputs and actor
  context to backend application capabilities. Keep persistence and hardware calls behind their
  existing repository or provider interfaces.
- Match the package's async calling conventions. Keep blocking I/O off the event loop. Inject a
  fake provider or repository when a test would otherwise need a real external dependency.
- Use the affected project's `pyproject.toml` for Python, Ruff and test settings. For backend
  examples, see [item routes](../../backend/app/api/v1/routes/items.py) and
  [item capabilities](../../backend/app/application/items/capabilities.py). For the standalone
  service, see [discovery providers](../../device-service/device_service/discovery.py).

## TypeScript and React

- Use `PascalCase` for components and `use…` names for hooks. Follow the nearby package's file
  naming and import conventions. Keep new code compatible with strict TypeScript and narrow
  unknown input before using it.
- Put shared API request and response types in `packages/api-client`. Keep client-specific
  rendering and platform APIs with the web or mobile app that uses them.
- Put workflow state in the feature or its hook and keep presentation state local to the component.
  Inspect existing UI primitives, feature components and forms before adding new ones. Follow the
  [frontend ownership guide](../architecture/frontend-component-architecture.md).

## Commits

- Split a multi-step change into commits with one purpose each. Plan the boundaries before editing
  and commit each working step as you finish it.
- Include the tests and any configuration needed for the behavior in the same commit. Each commit
  should leave the affected code buildable and its relevant checks passing. Keep dependent edits
  together when separating them would break an intermediate commit.
- Run the smallest relevant checks before each commit. Review the staged diff for unrelated changes
  and write a message that describes the change.
- For example, a discovery feature could first capture the existing HTTP contract in tests, then
  add a provider with fixture-based tests, then wire it into the appliance with packaging checks.
  A single cohesive fix can be one commit.

## Checks before review

Run the checks that cover the code you changed. From the repository root:

| Area | Commands |
| --- | --- |
| Backend | `cd backend && uv run python -m pytest && uv run ruff check app tests` |
| Device service | `cd device-service && uv run --locked pytest && uv run --locked ruff check` |
| Web | `pnpm --filter @wherehouse/web test` |
| TypeScript packages | `pnpm -r typecheck` |
| Raspberry Pi tooling | `pnpm pi:test` |

Use the [testing guide](testing.md) to choose the right test level. Cover reusable rules at the
application boundary and verify public contracts through their normal entry points. Report hardware
and deployment checks separately from tests that use fakes.
