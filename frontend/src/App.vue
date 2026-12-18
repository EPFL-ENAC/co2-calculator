<template>
  <DemoInstanceNotice v-if="showDemoNotice" @continue="onContinue" />
  <router-view v-else />
  <OutageLayer v-if="outageState === 'down'" />
</template>

<script setup lang="ts">
import { defineAsyncComponent, ref } from 'vue';
import { useI18n } from 'vue-i18n';
import { outageState } from '@/api/outage';
import { runtimeConfig } from '@/config/runtime';
import DemoInstanceNotice from '@/pages/DemoInstanceNotice.vue';
import { dismissDemoNotice, isDemoNoticeDismissed } from '@/utils/demoMode';

// Loaded on an outage only: the first load stays small.
const OutageLayer = defineAsyncComponent(
  () => import('@/components/layout/OutageLayer.vue'),
);

const { t } = useI18n();
// The tab title names the institution, so it is set at runtime (#3244).
// setLanguageCookieGuard sets it again when the language changes.
document.title = t('app_document_title');

const showDemoNotice = ref(runtimeConfig.demoMode && !isDemoNoticeDismissed());

function onContinue() {
  dismissDemoNotice();
  showDemoNotice.value = false;
}
</script>
