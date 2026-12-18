<template>
  <div>
    <div data-testid="result">{{ result }}</div>
    <OutageLayer v-if="outageState === 'down'" />
  </div>
</template>

<script setup lang="ts">
import { onMounted, ref } from 'vue';
import type { RouteLocationNormalized } from 'vue-router';
import { outageRecovery, outageState } from '@/api/outage';
import OutageLayer from '@/components/layout/OutageLayer.vue';
import { authGuard } from '@/router/guards/authGuard';

// Test-only driver for #3218: runs the real authGuard `runs` times for a
// signed-in page, against the GET /session the spec intercepts, and renders
// each outcome and the outage state after the last one.
const props = withDefaults(defineProps<{ runs?: number }>(), { runs: 1 });

const result = ref('pending');

const to = {
  name: 'home',
  fullPath: '/en/1-unit-a/2025/home',
  params: { language: 'en' },
  meta: { requiresAuth: true },
  matched: [],
} as unknown as RouteLocationNormalized;

onMounted(async () => {
  const outcomes: unknown[] = [];
  for (let i = 0; i < props.runs; i++) outcomes.push(await authGuard(to));
  result.value = JSON.stringify({
    outcomes,
    outage: `${outageState.value}:${outageRecovery.value}`,
  });
});
</script>
