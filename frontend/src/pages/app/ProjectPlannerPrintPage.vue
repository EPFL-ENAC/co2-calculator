<script setup lang="ts">
import { computed, onMounted, ref } from 'vue';
import { useI18n } from 'vue-i18n';
import BigNumber from '@/components/molecules/BigNumber.vue';
import ReportPage from '@/components/organisms/ReportPage.vue';
import CarbonFootPrintPerPersonChart from '@/components/charts/results/CarbonFootPrintPerPersonChart.vue';
import ModuleCarbonFootprintChart from '@/components/charts/results/ModuleCarbonFootprintChart.vue';
import PlannerGrantComparisonChart from '@/components/charts/results/PlannerGrantComparisonChart.vue';
import PlannerPrintEmissionTypesPage from '@/components/organisms/print/PlannerPrintEmissionTypesPage.vue';
import PlannerPrintHeadcountTable from '@/components/organisms/print/PlannerPrintHeadcountTable.vue';
import PlannerPrintYearPage from '@/components/organisms/print/PlannerPrintYearPage.vue';
import PrintReportShell from '@/components/organisms/print/PrintReportShell.vue';
import { useProjectPlannerPrintData } from '@/composables/print/useProjectPlannerPrintData';
import { formatYmd, parseUtcDate } from '@/utils/date';
import { formatTonnesCO2 } from '@/utils/number';
import { plannerPerFteRows } from '@/utils/plannerPerFte';
import {
  filledYearRange,
  formatYearRange,
  withYearRange,
} from '@/utils/plannerYearRange';
import { toPrintDocumentTitle } from '@/utils/unitPerimeterLabel';

const { t } = useI18n();

const {
  loading,
  notFound,
  plan,
  planYears,
  yearRangeLabel,
  scopeLabel,
  planBreakdown,
  grantBreakdown,
  viewAdditionalData,
  totalTonnesCo2eq,
  grantTotalTonnes,
  yearBreakdowns,
  yearTotalTonnes,
  headcountRows,
  sheets,
  initWorkspaceFromRoute,
  fetchAllData,
} = useProjectPlannerPrintData();

const perFteRows = computed(() =>
  plannerPerFteRows({
    isGrantProposal: plan.value?.is_grant_proposal === true,
    hasYearSections: planYears.value.length > 0,
    grantBreakdown: grantBreakdown.value,
    yearsBreakdown: planBreakdown.value,
    grantLabel: withYearRange(
      t('planner_project_grant_title'),
      grantYearRange.value,
    ),
    yearsLabel: withYearRange(
      t('planner_results_series_years'),
      effectiveYearRange.value,
    ),
  }),
);

const createdAtLabel = computed(() => {
  const createdAt = plan.value?.created_at;
  if (!createdAt) return '';
  return formatYmd(parseUtcDate(createdAt));
});

// A grant proposal with planned years carries both views, so the cover opens
// on the comparison chart the planner page shows (#1977).
const showComparison = computed(
  () => plan.value?.is_grant_proposal === true && planYears.value.length > 0,
);

// The Grant Proposal view spans the whole plan; the effective view spans
// only the years that hold data, falling back to the plan's full range
// while every year is still empty.
const grantYearRange = computed(() =>
  formatYearRange(plan.value?.start_year, plan.value?.end_year),
);
const effectiveYearRange = computed(
  () => filledYearRange(planYears.value) || grantYearRange.value,
);
const grantTotalTitle = computed(() =>
  withYearRange(t('planner_results_grant_total_title'), grantYearRange.value),
);
const yearsTotalTitle = computed(() =>
  withYearRange(
    t('planner_results_years_total_title'),
    effectiveYearRange.value,
  ),
);

// A failed load says so: it must not read as a missing plan (#3218).
const loadFailed = ref(false);
const emptyMessage = computed(() =>
  loadFailed.value ? t('load_failed_retry') : t('project_planner_not_found'),
);

onMounted(async () => {
  try {
    const resolved = await initWorkspaceFromRoute();
    if (!resolved) {
      notFound.value = true;
      return;
    }
    await fetchAllData();
  } catch {
    loadFailed.value = true;
    return;
  } finally {
    loading.value = false;
  }

  // Chrome seeds the "Save as PDF" filename from the document title.
  document.title = toPrintDocumentTitle(
    plan.value?.name ?? scopeLabel.value,
    t('planner_print_title'),
  );
});
</script>

<template>
  <PrintReportShell
    :loading="loading"
    :empty="loadFailed || notFound || plan === null"
    :empty-message="emptyMessage"
  >
    <template v-if="plan">
      <ReportPage
        :title="$t('planner_print_title')"
        :scope="scopeLabel"
        :page-number="1"
        :is-first="true"
        flow
      >
        <h2 class="text-h5 q-mt-none report-h2">
          {{ $t('planner_print_title') }}
        </h2>
        <div class="text-body2 text-secondary">{{ plan.name }}</div>

        <dl class="project-facts q-mt-md">
          <div class="project-facts__row">
            <dt>{{ $t('planner_year_selection_label') }}</dt>
            <dd>{{ yearRangeLabel || '–' }}</dd>
          </div>
          <div v-if="plan.creator_name" class="project-facts__row">
            <dt>{{ $t('planner_print_created_by') }}</dt>
            <dd>{{ plan.creator_name }}</dd>
          </div>
          <div v-if="createdAtLabel" class="project-facts__row">
            <dt>{{ $t('planner_print_created_on') }}</dt>
            <dd>{{ createdAtLabel }}</dd>
          </div>
        </dl>

        <div v-if="showComparison" class="row items-stretch no-wrap q-mt-md">
          <BigNumber
            class="col"
            :title="grantTotalTitle"
            :number="formatTonnesCO2(grantTotalTonnes)"
            color="info"
            :print-mode="true"
          />
          <BigNumber
            class="col q-ml-md"
            :title="yearsTotalTitle"
            :number="formatTonnesCO2(totalTonnesCo2eq)"
            :comparison="
              $t('planner_print_total_over_years', {
                count: planYears.length,
              })
            "
            color="info"
            :print-mode="true"
          />
        </div>
        <div v-else-if="plan.is_grant_proposal" class="q-mt-md">
          <BigNumber
            :title="grantTotalTitle"
            :number="formatTonnesCO2(grantTotalTonnes)"
            color="info"
            :print-mode="true"
          />
        </div>
        <div v-else class="q-mt-md">
          <BigNumber
            :title="$t('planner_results_total_tonnes_co2eq')"
            :number="formatTonnesCO2(totalTonnesCo2eq)"
            :comparison="
              $t('planner_print_total_over_years', {
                count: planYears.length,
              })
            "
            color="info"
            :print-mode="true"
          />
        </div>

        <section class="q-mt-md">
          <PlannerGrantComparisonChart
            v-if="showComparison"
            :title="
              $t('planner_results_comparison_chart_title', {
                name: plan.name,
              })
            "
            :grant-breakdown="grantBreakdown"
            :years-breakdown="planBreakdown"
            :grant-year-range="grantYearRange"
            :effective-year-range="effectiveYearRange"
            :active-categories-only="true"
            :view-additional-data="viewAdditionalData"
          />
          <ModuleCarbonFootprintChart
            v-else-if="plan.is_grant_proposal"
            :breakdown-data="grantBreakdown"
            :title="
              $t('planner_results_comparison_chart_title', { name: plan.name })
            "
            :view-additional-data="viewAdditionalData"
            :print-mode="true"
            :enforce-module-activation="false"
            :active-categories-only="true"
          />
          <ModuleCarbonFootprintChart
            v-else
            :breakdown-data="planBreakdown"
            :title="$t('planner_results_chart_title', { name: plan.name })"
            :view-additional-data="viewAdditionalData"
            :print-mode="true"
            :enforce-module-activation="false"
            :active-categories-only="true"
          />
        </section>

        <!-- Per-FTE chart of the results card (#2071); nothing to draw
             without headcount. -->
        <section v-if="perFteRows.length" class="q-mt-md">
          <CarbonFootPrintPerPersonChart
            :title="
              $t('planner_results_per_fte_chart_title', { name: plan.name })
            "
            :rows="perFteRows"
            headcount-validated
            :view-additional-data="viewAdditionalData"
            :enforce-module-activation="false"
          />
        </section>

        <p class="text-caption text-secondary q-mt-md q-mb-none">
          {{ $t('planner_print_methodology_note') }}
        </p>
      </ReportPage>

      <template v-for="sheet in sheets" :key="sheet.key">
        <PlannerPrintYearPage
          v-if="sheet.kind === 'year'"
          :year="sheet.year"
          :page-number="sheet.pageNumber"
          :scope="scopeLabel"
          :plan-name="plan.name"
          :breakdown="yearBreakdowns[sheet.year.id] ?? null"
          :total-tonnes="yearTotalTonnes(sheet.year)"
          :view-additional-data="viewAdditionalData"
        />

        <PlannerPrintEmissionTypesPage
          v-else-if="sheet.kind === 'emissions'"
          :year="sheet.year"
          :page-number="sheet.pageNumber"
          :scope="scopeLabel"
          :breakdown="yearBreakdowns[sheet.year.id] ?? null"
        />

        <ReportPage
          v-else
          :title="$t('headcount')"
          :scope="scopeLabel"
          :page-number="sheet.pageNumber"
          flow
        >
          <h2 class="text-h5 q-mt-none">{{ $t('headcount') }}</h2>
          <div class="text-body2 text-secondary q-mb-lg">
            {{ $t('planner_print_module_subtitle', { year: sheet.year.year }) }}
          </div>
          <PlannerPrintHeadcountTable
            :rows="headcountRows[sheet.year.id] ?? []"
          />
        </ReportPage>
      </template>
    </template>
  </PrintReportShell>
</template>

<style scoped lang="scss">
.report-h2 {
  letter-spacing: -0.01em;
}

.project-facts {
  margin: 0;
  font-size: 11px;

  &__row {
    display: flex;
    gap: 6px;
  }

  dt {
    opacity: 0.7;
  }

  dd {
    margin: 0;
    font-weight: 600;
  }
}
</style>
