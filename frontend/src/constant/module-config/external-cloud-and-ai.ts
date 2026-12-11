import { outlinedCategory } from '@quasar/extras/material-icons-outlined';
import { ModuleConfig, ModuleField } from '@/constant/moduleConfig';
import { formatTonnesCO2 } from '@/utils/number';
import {
  SUBMODULE_EXTERNAL_CLOUD_TYPES,
  MODULES,
  MODULES_THRESHOLD_TYPES,
} from '@/constant/modules';
import type { ExternalCloudSubType } from '@/constant/modules';
import type { Module } from '@/constant/modules';

const cloudFields: ModuleField[] = [
  {
    id: 'provider',
    optionsId: 'kind',
    labelKey: `${MODULES.ExternalCloudAndAI}.inputs.provider`,
    hideIn: { form: false },
    sortable: true,
    type: 'select',
    required: true,
    align: 'left',
    inputTypeName: 'QSelect',
    readOnly: false,
    editableInline: true,
    ratio: '1/2',
    icon: outlinedCategory,
    columnSize: 'md',
    tooltip:
      'module-external-cloud-and-ai-submodule-external_clouds-table-provider',
  },
  {
    id: 'service_type',
    labelKey: `${MODULES.ExternalCloudAndAI}.inputs.service_type`,
    hideIn: { form: false },
    optionsId: 'subkind',
    inputTypeName: 'QSelect',
    sortable: true,
    type: 'select',
    required: true,
    placeholder: 'e.g., Compute, Storage, Database (placeholder i18n)',
    align: 'left',
    readOnly: false,
    editableInline: true,
    ratio: '1/2',
    icon: outlinedCategory,
    columnSize: 'md',
    tooltip:
      'module-external-cloud-and-ai-submodule-external_clouds-table-service_type',
  },
  // {
  //   id: 'region',
  //   labelKey: `${MODULES.ExternalCloudAndAI}.inputs.region`,
  //   type: 'text',
  //   hideIn: { form: false },
  //   sortable: true,
  // },
  {
    id: 'spent_amount',
    labelKey: `${MODULES.ExternalCloudAndAI}.inputs.spent_amount`,
    type: 'number',
    required: true,
    editableInline: true,
    min: 0,
    step: 0.01,
    ratio: '3/4',
    hideIn: { form: false },
    sortable: true,
    columnSize: 'sm',
    tooltip:
      'module-external-cloud-and-ai-submodule-external_clouds-table-spent_amount',
  },
  {
    id: 'currency',
    labelKey: `${MODULES.ExternalCloudAndAI}.inputs.currency`,
    hint: `${MODULES.ExternalCloudAndAI}.inputs.currency-hint`,
    type: 'select',
    ratio: '1/4',
    editableInline: true,
    hideIn: { form: false },
    sortable: true,
    columnSize: 'sm',
    tooltip:
      'module-external-cloud-and-ai-submodule-external_clouds-table-currency',
    options: [
      { value: 'eur', label: 'EUR' },
      { value: 'chf', label: 'CHF' },
      { value: 'usd', label: 'USD' },
    ],
  },
  {
    id: 'kg_co2eq',
    align: 'right',
    labelKey: 'results_units_kg',
    type: 'number',
    hideIn: { form: true },
    sortable: true,
    columnSize: 'sm',
    tooltip:
      'module-external-cloud-and-ai-submodule-external_clouds-table-kg_co2eq',
  },
];

const externalAIFields: ModuleField[] = [
  {
    id: 'provider',
    labelKey: `${MODULES.ExternalCloudAndAI}.inputs.provider`,
    required: true,
    ratio: '4/12',
    hideIn: { table: false },
    editableInline: true,
    optionsId: 'kind',
    inputTypeName: 'QSelect',
    sortable: true,
    type: 'select',
    columnSize: 'md',
    tooltip:
      'module-external-cloud-and-ai-submodule-external_ai-table-provider',
  },
  {
    id: 'usage_type',
    labelKey: `${MODULES.ExternalCloudAndAI}.inputs.usage_type`,
    required: true,
    ratio: '4/12',
    hideIn: { table: false },
    editableInline: true,
    optionsId: 'subkind',
    inputTypeName: 'QSelect',
    sortable: true,
    type: 'select',
    columnSize: 'md',
    tooltip:
      'module-external-cloud-and-ai-submodule-external_ai-table-usage_type',
  },
  {
    id: 'fte_count',
    labelKey: `${MODULES.ExternalCloudAndAI}.inputs.fte_count`,
    type: 'number',
    required: true,
    editableInline: true,
    min: 0.1,
    step: 0.1,
    ratio: '4/12',
    sortable: true,
    hideIn: { table: false },
    // #2000: Calculator defaults to Headcount's validated total; Explorer
    // has no validated state of its own, so it starts empty instead.
    defaultFrom: 'total_fte',
    columnSize: 'sm',
    tooltip:
      'module-external-cloud-and-ai-submodule-external_ai-table-fte_count',
  },
  {
    id: 'requests_per_user_per_day',
    labelKey: `${MODULES.ExternalCloudAndAI}.inputs.requests_per_user_per_day`,
    type: 'select',
    required: true,
    editableInline: true,
    inputTypeName: 'QSelect',
    optionLabelsAreKeys: true,
    ratio: '4/12',
    sortable: true,
    hideIn: { table: false },
    columnSize: 'sm',
    tooltip:
      'module-external-cloud-and-ai-submodule-external_ai-table-requests_per_user_per_day',
    options: [
      {
        value: '1_5',
        label: `${MODULES.ExternalCloudAndAI}.inputs.requests_frequency.1_5`,
      },
      {
        value: '5_20',
        label: `${MODULES.ExternalCloudAndAI}.inputs.requests_frequency.5_20`,
      },
      {
        value: '20_100',
        label: `${MODULES.ExternalCloudAndAI}.inputs.requests_frequency.20_100`,
      },
      {
        value: 'gt_100',
        label: `${MODULES.ExternalCloudAndAI}.inputs.requests_frequency.gt_100`,
      },
    ],
  },
  {
    id: 'kg_co2eq',
    align: 'right',
    labelKey: 'results_units_kg',
    type: 'number',
    hideIn: { form: true },
    sortable: true,
    ratio: '4/12',
    columnSize: 'sm',
    tooltip:
      'module-external-cloud-and-ai-submodule-external_ai-table-kg_co2eq',
  },
];

export const externalCloudAndAi: ModuleConfig = {
  id: 'module_external_cloud_001',
  type: MODULES.ExternalCloudAndAI as Module,
  hasDescription: true,
  hasDescriptionSubtext: true,
  hasComparabilityNotice: true,
  description: 'Track external cloud services and AI usage',
  hasSubmodules: true,
  formStructure: 'perSubmodule',
  threshold: {
    type: MODULES_THRESHOLD_TYPES[0],
    value: 500, // kg CO₂-eq; implicit coloring only
  },
  numberFormatOptions: {
    minimumFractionDigits: 1,
    maximumFractionDigits: 1,
  },
  totalFormatter: formatTonnesCO2,
  submodules: [
    {
      id: SUBMODULE_EXTERNAL_CLOUD_TYPES.external_clouds,
      type: SUBMODULE_EXTERNAL_CLOUD_TYPES.external_clouds as ExternalCloudSubType,
      tableNameKey: `${MODULES.ExternalCloudAndAI}.cloud_services_table_title`,
      moduleFields: cloudFields,
    },
    {
      id: SUBMODULE_EXTERNAL_CLOUD_TYPES.external_ai,
      type: SUBMODULE_EXTERNAL_CLOUD_TYPES.external_ai as ExternalCloudSubType,
      tableNameKey: `${MODULES.ExternalCloudAndAI}.ai_usage_table_title`,
      moduleFields: externalAIFields,
    },
  ],
};
