<script setup lang="ts">
/**
 * The <router-view> of the pages that belong to a tool (#3429). A
 * deployment hides a tool with APP_TOOL_<NAME>_ENABLED=false: its pages
 * then show a notice, and the page itself is not drawn. A page with no
 * tool (home, documentation) always draws.
 */
import { computed } from 'vue';
import { useRoute } from 'vue-router';
import { useI18n } from 'vue-i18n';
import { outlinedInfo } from '@quasar/extras/material-icons-outlined';
import { runtimeConfig } from '@/config/runtime';
import { HOME_ROUTE_NAME } from '@/router/routeNames';

const route = useRoute();
const { t } = useI18n();

const toolIsOff = computed(() => {
  const tool = route.meta.carbonProject;
  return tool !== undefined && !runtimeConfig.tools[tool];
});

// A print page has more params than the home route takes.
const homeRoute = computed(() => ({
  name: HOME_ROUTE_NAME,
  params: {
    language: route.params.language,
    unit: route.params.unit,
    year: route.params.year,
  },
}));
</script>

<template>
  <q-page v-if="toolIsOff" class="tool-off-notice flex flex-center q-pa-md">
    <div class="column items-center q-gutter-y-lg text-center">
      <q-icon :name="outlinedInfo" size="lg" color="accent" />
      <div class="text-h4 text-weight-medium text-dark">
        {{ t('tool_off_title') }}
      </div>
      <p class="text-body1 text-grey-6 q-ma-none">
        {{ t('tool_off_message') }}
      </p>
      <q-btn
        color="accent"
        :to="homeRoute"
        :label="t('home')"
        unelevated
        no-caps
        class="text-weight-medium q-px-xl"
      />
    </div>
  </q-page>
  <router-view v-else />
</template>
