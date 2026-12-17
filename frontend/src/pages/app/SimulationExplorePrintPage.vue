<script setup lang="ts">
import { computed, onMounted, ref } from 'vue';
import { useI18n } from 'vue-i18n';
import ReportPage from '@/components/organisms/ReportPage.vue';
import BigNumber from '@/components/molecules/BigNumber.vue';
import CarbonFootPrintPerPersonChart from '@/components/charts/results/CarbonFootPrintPerPersonChart.vue';
import ModuleCarbonFootprintChart from '@/components/charts/results/ModuleCarbonFootprintChart.vue';
import PrintReportShell from '@/components/organisms/print/PrintReportShell.vue';
import SimulationExplorePrintModulePage from '@/components/organisms/print/SimulationExplorePrintModulePage.vue';
import { useSimulationExplorePrintData } from '@/composables/print/useSimulationExplorePrintData';
import { formatTonnesCO2 } from '@/utils/number';

const {
  currentYear,
  loading,
  noExploration,
  viewAdditionalData,
  totalTonnesCo2eq,
  breakdown,
  exploreModules,
  submoduleRows,
  headcountMembers,
  plannerHeadcountRows,
  initWorkspaceFromRoute,
  fetchAllData,
} = useSimulationExplorePrintData();

const { t } = useI18n();

// A failed load says so instead of loading forever (#3218).
const loadFailed = ref(false);
const emptyMessage = computed(() =>
  loadFailed.value
    ? t('load_failed_retry')
    : t('simulation_explore_print_no_exploration'),
);

onMounted(async () => {
  try {
    const carbonReportId = await initWorkspaceFromRoute();
    if (!carbonReportId) return;
    await fetchAllData(carbonReportId);
  } catch {
    loadFailed.value = true;
  }
});
</script>

<template>
  <PrintReportShell
    :loading="loading && !loadFailed"
    :empty="loadFailed || noExploration"
    :empty-message="emptyMessage"
  >
    <ReportPage
      :title="$t('simulation_explore_page_title')"
      :page-number="1"
      :is-first="true"
    >
      <h2 class="text-h5 q-mt-none">
        {{ $t('simulation_explore_page_title') }}
      </h2>
      <div class="text-body2 text-secondary q-mb-lg">
        {{ $t('simulation_explore_print_subtitle', { year: currentYear }) }}
      </div>

      <div class="q-mb-lg">
        <BigNumber
          :title="$t('simulation_explore_page_results_total_tonnes_co2eq')"
          :number="formatTonnesCO2(totalTonnesCo2eq)"
          color="accent"
          :print-mode="true"
        />
      </div>

      <section>
        <ModuleCarbonFootprintChart
          :breakdown-data="breakdown"
          :view-additional-data="viewAdditionalData"
        />
      </section>

      <!-- Per-FTE chart of the results card (#2071); nothing to draw
           without headcount. -->
      <section v-if="(breakdown?.total_fte ?? 0) > 0" class="q-mt-md">
        <CarbonFootPrintPerPersonChart
          :per-person-breakdown="breakdown?.per_person_breakdown"
          :validated-categories="breakdown?.validated_categories"
          headcount-validated
          :view-additional-data="viewAdditionalData"
        />
      </section>
    </ReportPage>

    <SimulationExplorePrintModulePage
      v-for="(m, idx) in exploreModules"
      :key="m.type"
      :module="m"
      :page-number="idx + 2"
      :current-year="currentYear"
      :submodule-rows="submoduleRows"
      :headcount-members="headcountMembers"
      :planner-headcount-rows="plannerHeadcountRows"
    />
  </PrintReportShell>
</template>

<style scoped lang="scss">
@media print {
  .bg-grey-3 {
    background: white !important;
  }
}
</style>
