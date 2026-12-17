---
status: delivered
issue: 3429
last_updated: 2026-12-17
summary: Three APP_TOOL_*_ENABLED values of the frontend hide the Calculator, the Explorer or the Planner. The home section is not drawn and the pages show a notice. The backend does not change.
---

# Hide a tool from the environment (#3429)

## Goal

A deployment chooses the tools that its home page shows: the Calculator,
the Explorer and the Planner. The choice comes from environment variables
only. There is no back-office page and no database table.

## Decisions

- The setting is cosmetic. It hides a section of the home page and the
  pages of the tool. It does not change a role or a right, so the
  backend does not change.
- A page of a hidden tool shows a notice that tells the user to contact
  the administrator. It does not redirect, so the user sees why the page
  is not there.
- The frontend reads the values from `/injectEnv.js`, like each other
  value of a deployment (#3244).
- A tool is on by default. Only the value `false` hides it, so a
  deployment that sets nothing keeps the three tools.

## Values

| Variable                      | Hides the home section of |
| ----------------------------- | ------------------------- |
| `APP_TOOL_CALCULATOR_ENABLED` | the Calculator            |
| `APP_TOOL_EXPLORER_ENABLED`   | the Explorer              |
| `APP_TOOL_PLANNER_ENABLED`    | the Planner               |

## Changes

- `frontend/docker/entrypoint.sh`: the three names are in `APP_NAMES`. A
  value that is not `true`, `false` or empty stops the startup.
- `frontend/src/config/runtime.ts`: `runtimeConfig.tools` holds one
  boolean per tool.
- `frontend/src/pages/app/HomePage.vue`: one `v-if` on each of the three
  sections.
- `frontend/src/components/organisms/layout/ToolRouterView.vue`: the
  `<router-view>` of the workspace pages and of the print pages. It shows
  the notice when the tool of the route (`meta.carbonProject`) is hidden.
- `frontend/src/layouts/MainLayout.vue`: no module sidebar when the
  Calculator is hidden.
- `frontend/src/router/routes.ts`: the Calculator pages (`module`,
  `results`, `results-print`) declare their tool.
- `helm/values.yaml`, `frontend/.env.example` and the infrastructure
  pages list the three values.

## Not in this plan

- The backend does not refuse the routes of a hidden tool. The API still
  answers a user who has the role.
- The back-office pages stay the same, with the Calculator results that
  they show.
- A back-office page that changes the setting without a restart.

A first version of this branch applied the setting in the backend, with a
404 on each route of a tool that was off. It was removed: the setting
changes no right, and the back-office, the sync routes and the audit
routes still served the same data.

## Tests

- `frontend/tests/unit/tool-visibility.spec.ts`: only `false` hides a
  tool.
- `frontend/tests/integration/tool-visibility.spec.ts`: the home page
  with no value and with two tools off, and the notice on a page of a
  hidden tool.
- `frontend/tests/integration/institution-script.spec.ts`: a wrong value
  stops the startup, and the script publishes the names that `runtime.ts`
  reads.
