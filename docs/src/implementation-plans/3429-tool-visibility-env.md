---
status: in-progress
issue: 3429
last_updated: 2026-12-17
summary: "Three backend variables turn the Calculator, the Explorer and the Planner on or off for a deployment. The backend answers 404 on the routes of a tool that is off. The frontend reads the list from the workspace-home payload and hides the rest. The back-office page of the issue is not built."
---

# Tool visibility from the environment (#3429)

Some institutions need only some of the tools. This plan gives a
deployment three variables. It does not build the back-office page of the
issue: the maintainer chose the environment only (2026-12-17).

## Decisions

- The setting is three booleans in `Settings`: `TOOL_CALCULATOR_ENABLED`,
  `TOOL_EXPLORER_ENABLED` and `TOOL_PLANNER_ENABLED`. Each one is `true`
  by default, so a deployment that sets nothing does not change.
- The setting is for the whole deployment. It is not per year and not per
  unit. A change needs a restart of the backend.
- The backend is the only source. The frontend has no `APP_*` variable
  for this. It reads `enabled_tools` from `GET /workspace/{unit}/{year}/home`,
  the call that each workspace page already makes.
- A tool that is off answers 404, not 403. For that deployment the tool
  does not exist, and the frontend turns a 403 into a redirect to
  `/unauthorized`.
- If the three variables are `false`, the app lifespan stops the boot
  (`assert_tool_settings`). The check is not a `Settings` validator.
- The frontend hides a tool until the backend gives the list. An absent
  list does not show every tool.

## Where the backend refuses

`app/core/tools.py` holds the `Tool` enum and the map from
`CarbonReportType` to a tool. The route dependency `tool_enabled` is in
`app/api/deps.py`. It resolves the session user first, so a caller with
no session gets 401 and does not learn which tools are on.

| Routes                                                        | Gate                                          |
| ------------------------------------------------------------- | --------------------------------------------- |
| every route that takes a `carbon_report_id`                   | `load_report_project` in `app/core/policy.py` |
| `/project-plans/*`                                            | router dependency, Planner                    |
| `/carbon-reports/simulator/explore/unit/{unit}/` (GET, POST)  | route dependency, Explorer                    |
| `/carbon-reports/unit/{unit}/`, `.../year/{year}/`, `POST /`  | route dependency, Calculator                  |
| `/unit/*` (unit totals, yearly emissions)                     | router dependency, Calculator                 |
| `/modules-stats/{unit}/{year}/{module}/stats` and `/merged/*` | route dependency, Calculator                  |

`load_report_project` loads the project of a report. If the tool of
that project is off, it refuses the report.
`require_plan_scope_for_report` and `check_module_permission_for_report`
both load the project through it.
Each report-addressed route calls one of the two, so a report id cannot
reach a tool that is off. A report with no project is gated as the
Calculator, the same as the module permission gate treats it.

The gates are on request entry points only. The workflows, the
recalculation and the planner prefill do not change.

## The shared workspace

`GET /workspace/{unit}/{year}/home` stays open with every combination. It
is the shell of the three tools: it gives the unit, the year
configuration, the permissions and the list of tools. It still needs the
Calculator report of the unit and year as its anchor, and returns its id.

- With the Calculator off, `stats` and `module_states` are empty. They are
  Calculator results.
- With the Planner off, `project_plans` is empty and the plans are not read.

The unit sync makes the Calculator report. A deployment with only the
Explorer still needs a unit, an open year and that report. #3428 covers
how a project maps to a unit there.

## Frontend

- `CARBON_PROJECT` names are the tool names. A route that declares
  `meta.carbonProject` is a page of that tool. `module` and `results` now
  declare `calculator`. Home, documentation and the
  back-office declare nothing and stay shared.
- The workspace store keeps `enabledTools`. `workspaceGuard` sends a page
  of a tool that is off to the home page (`redirectIfToolIsOff`).
- `HomePage.vue` draws the Calculator, Planner and Explorer sections only
  when their tool is on.

## Not in this plan

- The back-office page to turn tools on and off.
- "Remove the remaining EPFL dependencies from the Explorer path": #3246
  and #3428.
- The back-office with the Calculator off. Reporting, data management and
  year configuration stay as they are. The Explorer needs the factors and
  the year configuration that those pages manage.
- The other back-office routes: `/sync/*` (dispatch with a back-office
  permission, recalculation, recompute), `/audit/*` and `GET /files/{path}`.
- The planner prefill. With the Calculator off, a plan still copies the
  Calculator entries of its reference year.
- The three print pages. They are outside the workspace route, so the
  guard does not redirect them. The backend refuses their data with 404.

## Tests

- `backend/tests/unit/core/test_tools.py`: defaults, the 404, the map from
  report type to tool, the boot check.
- `backend/tests/unit/v1/test_report_access_e2e.py`: real routes answer
  404 for a report of a tool that is off, and for each unit-addressed
  route.
- `backend/tests/unit/v1/test_workspace_home.py`: `enabled_tools`, and no
  Calculator figures or plans for a tool that is off.
- `frontend/tests/unit/tool-visibility.spec.ts`: the route decision.
- `frontend/tests/integration/tool-visibility.spec.ts`: the home sections
  and the redirect with only the Explorer on.

## Documentation

`docs/src/infra/08-new-institution.md` ("Choose the tools"),
`backend/.env.example` and `helm/values.yaml`.
