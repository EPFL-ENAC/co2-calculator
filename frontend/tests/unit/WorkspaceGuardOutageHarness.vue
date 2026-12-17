<template>
  <div data-testid="result">{{ result }}</div>
</template>

<script setup lang="ts">
import { onMounted, ref } from 'vue';
import type { RouteLocationNormalized } from 'vue-router';
import workspaceGuard from '@/router/guards/workspaceGuard';
import redirectToDefaultRoute from '@/router/guards/redirectToDefaultRoute';
import { WORKSPACE_ROUTE_NAME } from '@/router/routeNames';
import { useWorkspaceStore, type Unit } from '@/stores/workspace';
import { useYearConfigStore } from '@/stores/yearConfig';

// Test-only driver for #3218: puts a user on unit 1, year 2025, then runs the
// real guard for a navigation, against the network the spec intercepts. It
// renders what the guard returned and the store state after it.
const props = defineProps<{
  guard: 'workspace' | 'landing';
  toUnit?: string;
  noUnits?: boolean;
}>();

const result = ref('pending');

function unit(id: number, name: string): Unit {
  return {
    id,
    name,
    institutional_id: String(id),
    principal_user_id: '1',
    principal_user_function: 'principal',
    principal_user_name: 'A principal',
    affiliations: [],
    current_user_role: 'principal',
  };
}

function route(unitParam: string): RouteLocationNormalized {
  return {
    name: 'home',
    params: { language: 'en', unit: unitParam, year: '2025' },
    meta: {},
    matched: [{ name: WORKSPACE_ROUTE_NAME }],
  } as unknown as RouteLocationNormalized;
}

onMounted(async () => {
  const workspaceStore = useWorkspaceStore();
  const yearConfigStore = useYearConfigStore();
  const current = unit(1, 'unit a');
  workspaceStore.setUnits(props.noUnits ? [] : [current, unit(2, 'unit b')]);
  workspaceStore.setSelectedParams({ unit: '1-unit-a', year: 2025 });
  workspaceStore.setUnit(current);
  workspaceStore.setYear(2025);
  yearConfigStore.setConfiguredYears([
    { year: 2025, is_started: true, updated_at: '2025-01-01T00:00:00Z' },
  ]);

  const to = route(props.toUnit ?? '2-unit-b');
  const outcome =
    props.guard === 'workspace'
      ? await workspaceGuard(to, route('1-unit-a'))
      : await redirectToDefaultRoute(to);

  result.value = JSON.stringify({
    outcome,
    years: yearConfigStore.configuredYears.length,
    units: workspaceStore.units.length,
    params: workspaceStore.selectedParams?.unit ?? null,
    unit: workspaceStore.selectedUnit?.id ?? null,
  });
});
</script>
