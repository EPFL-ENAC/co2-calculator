<template>
  <div>
    <input v-model="typed" data-testid="typed" />
    <button data-testid="fetch" @click="fetchMany">fetch</button>
    <div data-testid="state">{{ outageState }}</div>
    <OutageLayer v-if="outageState === 'down'" />
  </div>
</template>

<script setup lang="ts">
import { ref } from 'vue';
import { api } from '@/api/http';
import { outageState } from '@/api/outage';
import OutageLayer from '@/components/layout/OutageLayer.vue';

// Test-only stand-in for App.vue (#3218): the layer above a page that holds
// typed input, and a button that sends `count` requests at once.
const props = withDefaults(defineProps<{ count?: number }>(), { count: 1 });

const typed = ref('');

function fetchMany() {
  for (let i = 0; i < props.count; i++) {
    api.get('outage-target').catch(() => undefined);
  }
}
</script>
