/**
 * Which carbon project a page's module calls address.
 *
 * Each project stores its data in its own `carbon_reports` row, so this decides
 * where a page reads and — more importantly — writes. Pages declare it on their
 * route (`meta.carbonProject`); routes that declare nothing address the
 * Calculator, which is the only project addressed by unit + year.
 *
 * The same names are the tools a deployment can turn off (#3429): the backend
 * sends the enabled ones as `enabled_tools`. A route that declares a project
 * is a page of that tool. The shared pages (home, documentation) declare none.
 *
 * The values are names, not the legacy 0/1/2 codes: those were the
 * `carbon_project_type` query param the backend dropped in #1556, and the
 * backend's own enum is `CarbonReportType` ("Calculator" / "Simulator_Explore"
 * / "Simulator_Plan").
 */
export const CARBON_PROJECT = {
  calculator: 'calculator',
  explorer: 'explorer',
  planner: 'planner',
} as const;

export type CarbonProject =
  (typeof CARBON_PROJECT)[keyof typeof CARBON_PROJECT];

declare module 'vue-router' {
  interface RouteMeta {
    /** The tool this page belongs to; shared pages declare none. */
    carbonProject?: CarbonProject;
  }
}

export function resolveCarbonProject(
  meta: { carbonProject?: CarbonProject } | undefined,
): CarbonProject {
  return meta?.carbonProject ?? CARBON_PROJECT.calculator;
}

/** False when the route is a page of a tool that this deployment turned off. */
export function isRouteToolEnabled(
  meta: { carbonProject?: CarbonProject } | undefined,
  enabledTools: readonly CarbonProject[],
): boolean {
  return !meta?.carbonProject || enabledTools.includes(meta.carbonProject);
}

/**
 * The endpoint that resolves unit (+ year, calculator only) to this
 * project's report id.
 *
 * A plan holds one report per year per plan, so unit/year cannot identify one:
 * planner callers pass the report id and never come here. Reaching this with
 * the planner is a bug, and it throws rather than falling back to the
 * Calculator — that fallback would write plan edits into real Calculator data.
 *
 * `year` is ignored for the explorer (#2656): the sandbox is unkeyed by
 * year now, so callers still pass whatever year is in context (it only
 * matters for the module store's own report-id cache key) but it never
 * reaches the URL.
 */
export function carbonReportLookupPath(
  project: CarbonProject,
  unit: number | string,
  year: number | string,
): string {
  const u = encodeURIComponent(unit);
  switch (project) {
    case CARBON_PROJECT.explorer:
      return `carbon-reports/simulator/explore/unit/${u}/`;
    case CARBON_PROJECT.calculator:
      return `carbon-reports/unit/${u}/year/${encodeURIComponent(year)}/`;
    case CARBON_PROJECT.planner:
      throw new Error('Planner module calls must pass a carbonReportId');
  }
}
