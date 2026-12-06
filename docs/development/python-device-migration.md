# WhereHouse .NET to Python migration

## Audit at main commit 1d877dd

| Area | Findings |
| --- | --- |
| Runtime | The five C# files under `device-service/src` build a .NET 10 ASP.NET Core minimal API with no explicit NuGet dependencies. Development launch profiles bind HTTP 5185 and optionally HTTPS 7167. Logging uses ASP.NET configuration. |
| Contract | Anonymous GET endpoints serve health and discovery. Discovery is async, cancellation-aware, and sorted by name, with a case-insensitive query key and case-sensitive enum names. The wire model uses camel-case keys, enum names, and nullable manufacturer/model. Discovery logs start, count, and cancellation. |
| Hardware | The service registers a singleton fake provider with a 500 ms delay and two Brother examples. There are no printer calls, USB bindings, sockets for discovery, scanner adapters, device SDKs, or device permissions in this service. |
| Clients and data | The backend, mobile, web and shared client have no calls to the discovery service. The backend's paired-device routes and persistence represent app credentials and sessions. There is no discovery database or schema migration. |
| Deployment | The local app stack, Raspberry Pi image, signed OTA release and its updater package the application API, web and PostgreSQL. They never shipped the C# service. Both existing release workflows have no dependency on .NET. |
| Tooling | The other project is the C# vertical formatter. It uses Roslyn 5.3.0 and its locked transitive NuGet dependencies. The Node CLI, VS Code extension/configurator, setup script, formatter tests, and formatting guide expose this adapter for C# files. Python and JS/TS already use independent formatters. |

## Cutover sequence

1. Verify both services against the same HTTP suite before switching. The
   legacy service at `1d877dd` and the Python process passed all 18 HTTP cases
   locally. A live client disconnect also cancelled discovery on both servers.
   Keep fixture IDs, ordering, JSON, filter semantics, invalid-request status,
   cancellation, and logging covered. Preserve the service boundary and the
   existing standalone HTTP port.
2. Build and smoke-test the independent Python container on ARM64. Exercise
   health, filters, and restart on Pi 4 and Pi 5 before making a Pi deployment
   claim. Keep the discovery service opt-in until a product consumer exists.
   The signed OTA and image service lists remain scoped to the shipped app.
3. The legacy service project was removed after live HTTP parity. For rollback
   or re-baselining, check out `1d877dd` in a separate directory and launch its
   service on a different port. Point this branch's HTTP suite at that port.
4. The formatter remains on Roslyn. Seven exact-output or rejection fixtures
   are available in `tools/formatting/tests/csharp-baseline.json`, alongside
   existing behavior tests. Tree-sitter parsed the six valid fixtures and
   flagged the incomplete one. ClangFormat's Microsoft style matched none of
   the six outputs. Evaluate a Python formatting implementation against these cases
   and extend the corpus with historical repository files and more C# syntax.
   Compare token preservation, idempotence and syntax rejection. Switch the
   existing CLI and VS Code adapter after parity, then remove the Roslyn project,
   lock and .NET setup requirement.
5. Audit the remaining tracked source and tooling for .NET entry points. Run
   the Python service and formatting suites in an environment with no .NET SDK.

Real printer discovery, printing and scanning are separate capabilities. If
implemented later, validate real USB enumeration and reconnects with the QL-800
and network discovery with the QL-820NWB, including permissions, timeout, and
device removal. The current migration can only demonstrate simulated discovery.

## Local evidence

The Python suite passed on Python 3.13. Compose configuration validation passed.
The Docker daemon was unavailable, so the ARM64 container build and Pi 4/5
validation remain pending. The new CI workflow builds the container and runs
the same HTTP contract suite on an ARM64 runner.
