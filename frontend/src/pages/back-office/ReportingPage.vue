<script setup lang="ts">
import { outlinedIncompleteCircle } from '@quasar/extras/material-icons-outlined';
import { computed, nextTick, onMounted, ref } from 'vue';
import { BACKOFFICE_NAV } from '@/constant/navigation';
import { MODULE_CARDS } from '@/constant/moduleCards';
import type { Module } from '@/constant/modules';
import { MODULE_STATES, type ModuleState } from '@/constant/moduleStates';
import type { UnitFilters } from '@/stores/backoffice';
import { useBackofficeStore } from '@/stores/backoffice';
import ModuleCarbonFootprintChart from '@/components/charts/results/ModuleCarbonFootprintChart.vue';
import NavigationHeader from '@/components/organisms/backoffice/NavigationHeader.vue';
import ModuleSelector, {
  type ModuleStateData,
} from '@/components/organisms/backoffice/reporting/ModuleSelector.vue';
import ReportingStatCards from '@/components/organisms/backoffice/reporting/ReportingStatCards.vue';
import ReportingStatCardUnit from '@/components/organisms/backoffice/reporting/ReportingStatCardUnit.vue';
import { type ReportingStats } from '@/api/backoffice';
import ReportingYear from '@/components/organisms/backoffice/reporting/ReportingYear.vue';
import ReportingFilters from '@/components/organisms/backoffice/reporting/ReportingFilters.vue';
import UnitsTable from '@/components/organisms/backoffice/reporting/UnitsTable.vue';
import ReportExport from '@/components/organisms/backoffice/reporting/ReportExport.vue';
import UnitDialogue from '@/components/organisms/backoffice/reporting/UnitDialogue.vue';
import CompletionRateBar from '@/components/organisms/backoffice/reporting/CompletionRateBar.vue';
import CarbonFootPrintPerPersonChart from '@/components/charts/results/CarbonFootPrintPerPersonChart.vue';
import EmissionBreakdownChart from '@/components/charts/EmissionBreakdownChart.vue';
import ItFocusSection from '@/components/organisms/ItFocusSection.vue';
import { useRouter } from 'vue-router';
const backofficeStore = useBackofficeStore();
const router = useRouter();
const moduleStates = ref<Map<Module, ModuleStateData>>(new Map());

const allStatesSelected = computed(() => {
  const allStates = Object.values(MODULE_STATES);
  return MODULE_CARDS.every((card) => {
    const data = moduleStates.value.get(card.module);
    return data && data.states.length === allStates.length;
  });
});

async function toggleSelectAll(shouldSelectAll: boolean) {
  const allStates = Object.values(MODULE_STATES);

  // Create a new Map to ensure reactivity
  const newModuleStates = new Map<Module, ModuleStateData>();
  MODULE_CARDS.forEach((card) => {
    newModuleStates.set(card.module, {
      module: card.module,
      states: shouldSelectAll ? [...allStates] : [],
    });
  });
  moduleStates.value = newModuleStates;

  // Wait for computed property to update before fetching
  await nextTick();
  // Always fetch units after toggling - this ensures the table refreshes
  await fetchUnits();
}

// Populated by ReportingYear, which defaults to the latest configured year.
const selectedYears = ref<string[]>([]);

// Track selected hierarchy filters from ReportingFilters
const selectedPathAffiliation = ref<number[]>([]);
const selectedPathLvl4 = ref<number[]>([]);
const selectedCompletionStatus = ref<string | number>('');

function handleFiltersUpdate(payload: {
  path_affiliation: number[];
  path_lvl4: number[];
  overall_status: string | number;
}) {
  selectedPathAffiliation.value = payload.path_affiliation;
  selectedPathLvl4.value = payload.path_lvl4;
  selectedCompletionStatus.value = payload.overall_status;
  fetchUnits();
}

const alert = ref(false);
const selectedUnitId = ref<string | number>('');

const units = computed(() => backofficeStore.units);
const loading = computed(() => backofficeStore.unitsLoading);
const reportingEmissionBreakdown = computed(
  () => units.value?.emission_breakdown ?? null,
);
const reportingItBreakdown = computed(() => units.value?.it_breakdown ?? null);

const tableRows = computed(() => units.value?.data ?? []);
const validatedCount = computed(() => units.value?.validated_units_count ?? 0);
const tableTotal = computed(() => units.value?.total_units_count ?? 0);
const paginationMeta = computed(() => units.value?.pagination);

const usageStats = computed<ReportingStats>(() => ({
  [MODULE_STATES.Default]: units.value?.not_started_units_count ?? 0,
  [MODULE_STATES.InProgress]: units.value?.in_progress_units_count ?? 0,
  [MODULE_STATES.Validated]: units.value?.validated_units_count ?? 0,
}));

const moduleStats = computed<ReportingStats>(() => {
  const counts = units.value?.module_status_counts ?? {};
  return {
    [MODULE_STATES.Default]: counts[0] ?? 0,
    [MODULE_STATES.InProgress]: counts[1] ?? 0,
    [MODULE_STATES.Validated]: counts[2] ?? 0,
  };
});

const totalModules = computed(() => {
  const counts = units.value?.module_status_counts ?? {};
  return Object.values(counts).reduce((a, b) => a + b, 0);
});

const unitFilters = computed<UnitFilters>(() => {
  const modules = [];
  moduleStates.value.forEach((data) => {
    data.states.forEach((state) => {
      modules.push({ module: data.module, state });
    });
  });

  return {
    path_affiliation:
      selectedPathAffiliation.value.length > 0
        ? selectedPathAffiliation.value
        : undefined,
    path_lvl4:
      selectedPathLvl4.value.length > 0 ? selectedPathLvl4.value : undefined,
    years: selectedYears.value,
    overall_status:
      selectedCompletionStatus.value !== ''
        ? selectedCompletionStatus.value
        : undefined,
    modules,
  } as UnitFilters;
});

async function fetchUnits() {
  if (selectedYears.value.length === 0) {
    backofficeStore.units = null;
    return;
  }
  await backofficeStore.getUnits(unitFilters.value);
}

onMounted(async () => {
  // Initialize all modules with all states selected by default
  const allStates = Object.values(MODULE_STATES);
  MODULE_CARDS.forEach((card) => {
    moduleStates.value.set(card.module, {
      module: card.module,
      states: [...allStates],
    });
  });

  // await backofficeStore.getAvailableYears();
  // await fetchUnits();
});

function handleViewUnit(unitId: string | number) {
  selectedUnitId.value = unitId;
  // alert.value = true;
  // WARNING, don't work if several selected YEARS
  router.push({
    name: 'results',
    params: { unit: unitId, year: selectedYears.value[0] },
  });
}

async function handleModuleStateUpdate(module: Module, states: ModuleState[]) {
  moduleStates.value.set(module, {
    module,
    states: [...states],
  });
  // Trigger reactivity by reassigning
  moduleStates.value = new Map(moduleStates.value);
  // Wait for computed property to update before fetching
  await nextTick();
  await fetchUnits();
}
</script>

<template>
  <q-page>
    <navigation-header :item="BACKOFFICE_NAV.BACKOFFICE_REPORTING" />
    <div class="q-my-xl q-mx-lg">
      <div class="container full-width">
        <div class="q-mb-xs">
          <span class="text-h5 text-weight-medium">{{
            $t('backoffice_reporting_year_title')
          }}</span>
        </div>
        <span class="text-body2">{{
          $t('backoffice_reporting_year_description')
        }}</span>
        <ReportingYear
          @update:years="
            (y) => {
              console.log('Selected years:', y);
              selectedYears = y;
              fetchUnits();
            }
          "
        />
      </div>
      <div class="q-mt-xl">
        <ReportingFilters @update:filters="handleFiltersUpdate" />
      </div>
      <div class="q-mt-xl">
        <q-expansion-item
          :icon="outlinedIncompleteCircle"
          :label="
            $t('backoffice_reporting_module_status_label', {
              count: $t('backoffice_reporting_all_modules'),
            })
          "
        >
          <template #header>
            <div class="flex justify-between items-center" style="width: 100%">
              <span class="text-body1 text-weight-medium">{{
                $t('backoffice_reporting_module_status_label', {
                  count: $t('backoffice_reporting_all_modules'),
                })
              }}</span>
              <q-checkbox
                :model-value="allStatesSelected"
                :label="
                  allStatesSelected
                    ? $t('backoffice_reporting_unselect_all')
                    : $t('backoffice_reporting_select_all')
                "
                color="accent"
                size="sm"
                @update:model-value="(value) => toggleSelectAll(value)"
                @click.stop
              />
            </div>
          </template>
          <div class="q-pa-md">
            <div class="grid-3-col">
              <template
                v-for="moduleCard in MODULE_CARDS"
                :key="moduleCard.module"
              >
                <ModuleSelector
                  :module-card="moduleCard"
                  :model-value="
                    moduleStates.get(moduleCard.module)?.states || []
                  "
                  @update:model-value="
                    (states) =>
                      handleModuleStateUpdate(moduleCard.module, states)
                  "
                />
              </template>
            </div>
          </div>
        </q-expansion-item>
      </div>
      <div class="q-mt-xl">
        <UnitsTable
          :units="tableRows"
          :pagination-meta="paginationMeta"
          :loading="loading"
          :selected-years-count="selectedYears.length"
          @request-data="fetchUnits"
          @view-unit="handleViewUnit"
        />
      </div>

      <div class="q-mt-xl">
        <CompletionRateBar
          :validated-units="validatedCount"
          :total-units="tableTotal"
          :scope-label="$t('backoffice_reporting_completion_bar_scope_table')"
        />
      </div>
      <q-card
        flat
        class="q-mt-xl"
        style="display: grid; grid-template-columns: 2fr 1fr; gap: 16px"
      >
        <!-- This page aggregates data across an admin-chosen set of years/units
             with no single "current year" loaded into yearConfigStore, so the
             charts' default module/submodule-activation filtering (which reads
             that single-year config) must be disabled here. -->
        <ModuleCarbonFootprintChart
          :breakdown-data="reportingEmissionBreakdown"
          :title="$t('backoffice_reporting_aggregated_results_title')"
          :enforce-module-activation="false"
        />
        <CarbonFootPrintPerPersonChart
          :per-person-breakdown="
            reportingEmissionBreakdown?.per_person_breakdown ?? null
          "
          :validated-categories="
            reportingEmissionBreakdown?.validated_categories ?? null
          "
          :headcount-validated="
            reportingEmissionBreakdown?.headcount_validated ?? false
          "
          :show-validation-placeholder="false"
          :title="$t('backoffice_reporting_aggregated_results_per_fte_title')"
          :enforce-module-activation="false"
        />
      </q-card>
      <EmissionBreakdownChart
        :breakdown-data="reportingEmissionBreakdown"
        class="q-mt-xl"
      />
      <q-card v-if="reportingItBreakdown" flat bordered class="q-mt-xl">
        <ItFocusSection
          :data="reportingItBreakdown"
          :loading="loading"
          :compact="true"
          :enforce-module-activation="false"
        />
      </q-card>
      <div class="flex justify-between items-center q-pt-xl q-pb-md">
        <span class="text-body1 text-weight-medium">{{
          $t('backoffice_reporting_usage_statistic')
        }}</span>
      </div>
      <ReportingStatCards
        v-if="tableRows.length > 1"
        :stats="usageStats"
        :loading="loading"
      />
      <ReportingStatCardUnit
        v-else-if="tableRows.length === 1"
        :validated-modules="moduleStats[MODULE_STATES.Validated]"
        :total-modules="totalModules"
        :loading="loading"
      />
      <div class="q-mt-xl">
        <div class="container full-width">
          <div class="q-mb-xs">
            <span class="text-h5 text-weight-medium">{{
              $t('backoffice_reporting_generate_report_title')
            }}</span>
          </div>
          <span class="text-body2">{{
            $t('backoffice_reporting_generate_report_description')
          }}</span>

          <ReportExport
            :unit-filters="unitFilters"
            :has-data="tableTotal > 0"
          />
        </div>
      </div>
      <UnitDialogue v-model:model-value="alert" :unit-id="selectedUnitId" />
    </div>
  </q-page>
</template>
