<script setup lang="ts">
import { outlinedDownload } from '@quasar/extras/material-icons-outlined';
import { computed, ref } from 'vue';

import BigNumber from '@/components/molecules/BigNumber.vue';
import ModuleComparabilityNotice from '@/components/molecules/ModuleComparabilityNotice.vue';
import { MODULES } from '@/constant/modules';
import { useYearConfigStore } from '@/stores/yearConfig';
import ItFocusBreakdownChart from '@/components/charts/results/ItFocusBreakdownChart.vue';
import { nOrDash } from '@/utils/number';
import type { ItBreakdownResponse } from '@/stores/modules';

const props = withDefaults(
  defineProps<{
    data: ItBreakdownResponse | null;
    loading?: boolean;
    /** From results summary; used for equivalent car km (kg CO₂-eq / km). */
    co2PerKmKg?: number;
    /** Carbon report year (Results page selected year). */
    year?: number;
    printMode?: boolean;
    compact?: boolean;
    enforceModuleActivation?: boolean;
  }>(),
  {
    loading: false,
    co2PerKmKg: 0,
    year: undefined,
    printMode: false,
    compact: false,
    enforceModuleActivation: true,
  },
);

const yearConfigStore = useYearConfigStore();

const breakdownChartRef = ref<{ downloadPNG: () => Promise<void> } | null>(
  null,
);

const IT_FOCUS_CATEGORY_ORDER = [
  'equipment_it',
  'external_cloud_and_ai',
  'purchases_it',
  'research_facilities_it',
] as const;

const validatedKeys = computed(
  () => new Set(props.data?.validated_sources ?? []),
);

const displayTotalItTonnes = computed(() => {
  if (!props.data) return 0;
  let sum = 0;
  for (const key of IT_FOCUS_CATEGORY_ORDER) {
    if (validatedKeys.value.has(key)) {
      const cat = props.data.categories.find((c) => c.category_key === key);
      if (cat) sum += cat.tonnes_co2eq;
    }
  }
  return sum;
});

// One decimal even above 1 t, so the total visibly matches the sum of the
// per-category values (0.8 + 0.4 must read "1.2", not "1").
const displayTotalItLabel = computed(() =>
  nOrDash(displayTotalItTonnes.value, {
    options: { minimumFractionDigits: 0, maximumFractionDigits: 1 },
  }),
);

const hasData = computed(() => !!props.data);

// The clouds notice only makes sense when the chart shows external cloud
// emissions: validated and above zero, with the module active this year.
const showCloudNotice = computed(() => {
  const cloud = props.data?.categories.find(
    (c) => c.category_key === 'external_cloud_and_ai',
  );
  const hasCloudData =
    validatedKeys.value.has('external_cloud_and_ai') &&
    cloud !== undefined &&
    cloud.tonnes_co2eq > 0;
  if (!props.enforceModuleActivation) return hasCloudData;
  return (
    hasCloudData && yearConfigStore.isModuleVisible(MODULES.ExternalCloudAndAI)
  );
});

const downloadPNG = () => breakdownChartRef.value?.downloadPNG();
</script>

<template>
  <div>
    <template v-if="!printMode">
      <div class="q-pt-lg q-px-lg q-pb-md">
        <h2 class="text-h2 text-weight-medium">
          {{ $t('it-title') }}
        </h2>
        <span class="text-body1 text-secondary">{{
          $t('it-subtitle', { year: year ?? '' })
        }}</span>
      </div>
      <q-separator />
    </template>

    <!-- Summary numbers -->
    <div v-if="data" class="it-stats-row" :class="{ 'q-px-lg': !printMode }">
      <div class="it-stats-row__item">
        <BigNumber
          :title="$t('it-focus-total')"
          :number="displayTotalItLabel"
          comparison=""
          color="info"
          :bordered="false"
          :print-mode="printMode"
        />
      </div>

      <q-separator vertical />

      <div class="it-stats-row__item">
        <BigNumber
          :title="$t('it-focus-share-of-total')"
          :number="
            data.percentage_of_validated_total != null
              ? `${Math.round(data.percentage_of_validated_total)}%`
              : '-'
          "
          :comparison="$t('it-focus-share-of-total-hint')"
          hide-unit
          color="info"
          :bordered="false"
          :print-mode="printMode"
        />
      </div>
    </div>

    <template v-if="!loading && data">
      <q-separator v-if="!printMode" />

      <q-card v-if="hasData" flat :bordered="printMode" class="q-mb-lg q-px-lg">
        <ItFocusBreakdownChart
          ref="breakdownChartRef"
          :data="data"
          :print-mode="printMode"
          :compact="compact"
        />
      </q-card>

      <template v-if="!printMode">
        <!-- IT focus shows external and internal clouds side by side (#3399). -->
        <template v-if="showCloudNotice">
          <q-separator />
          <ModuleComparabilityNotice
            :module="MODULES.ExternalCloudAndAI"
            title-key="it-focus-comparability-notice-title"
            class="it-focus-notice"
          />
        </template>
        <q-separator />
        <q-card-section class="flex justify-start q-gutter-sm">
          <q-btn
            unelevated
            no-caps
            outline
            :icon="outlinedDownload"
            :label="$t('common_download_as_png')"
            size="xs"
            dense
            class="text-weight-bold q-px-sm"
            @click="downloadPNG"
          />
        </q-card-section>
      </template>
    </template>

    <!-- Loading state -->
    <div v-else-if="loading" class="flex justify-center q-pa-xl">
      <q-spinner color="accent" size="40px" />
    </div>
  </div>
</template>

<style scoped lang="scss">
@use '@/css/02-tokens' as tokens;

// Lines the notice up with the section header, which uses q-px-lg.
.it-focus-notice {
  --notice-padding-x: #{tokens.$spacing-xl};
}

.it-stats-row {
  display: flex;
  flex-direction: row;
  align-items: stretch;
}

.it-stats-row__item {
  flex: 1;

  :deep(.q-card) {
    border: none !important;
    box-shadow: none !important;
  }
}
</style>
