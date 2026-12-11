import { Threshold } from '@/constant/modules';
import type { AllSubmoduleTypes } from '@/constant/modules';
export type FormStructure = 'single' | 'perSubmodule' | 'grouped';

export const COLUMN_SIZES = {
  xs: 80,
  sm: 120,
  md: 160,
  lg: 200,
  xl: 260,
} as const;

export type ColumnSize = keyof typeof COLUMN_SIZES;
export type FieldType =
  | 'text'
  | 'number'
  | 'select'
  | 'date'
  | 'checkbox'
  | 'boolean'
  | 'radio-group'
  | 'direction-input'
  | 'headcount-member-select';

export interface ConditionalVisibility {
  showWhen?: {
    fieldId: string;
    value: boolean | string | number | null;
  };
  hideWhen?: {
    fieldId: string;
    value: boolean | string | number | null;
  };
}

export interface ConditionalRatio {
  when: {
    fieldId: string;
    value: boolean | string | number | null;
  };
  ratio: string;
}

export interface ConditionalOptions {
  when: {
    fieldId: string;
    value: boolean | string | number | null;
  };
  showOptions: string[]; // Array of option values to show when condition is met
}

// Support multiple conditional options - first matching condition wins
export type ConditionalOptionsConfig =
  ConditionalOptions | ConditionalOptions[];

export interface ConditionalBounds {
  /** Field whose value selects the bounds (e.g. the mirrored `use_unit`). */
  fieldId: string;
  byValue: Record<string, { max?: number; integer?: boolean }>;
}

export interface ModuleField {
  id: string;
  label?: string;
  labelKey?: string | string[];
  type: FieldType;
  required?: boolean;
  requiredMessageKey?: string;
  placeholder?: string;
  hint?: string;
  min?: number;
  max?: number;
  step?: number;
  // Reject typed values with more than N decimal places (form + inline edit).
  maxDecimals?: number;
  default?: string | number | boolean;
  defaultFrom?: 'total_fte';
  /** Pre-filled only in the Planner (i.e. when the form's report has a `carbonReportId`). */
  plannerDefault?: string;
  /** Pre-filled only in the Explorer — overrides `defaultFrom` there. */
  explorerDefault?: string | number | null;
  options?: Array<{ value: string; label: string }>;
  optionsId?: string; // ID to fetch options from store (kind or subkind)
  // Server-side typeahead (#2391 decision 4): options come from the
  // `taxonomies/module/{module}/{data_entry}/options` search endpoint per
  // keystroke instead of the full taxonomy tree. For kind fields whose
  // option list is too large to ship (purchase: ~17k UNSPSC codes).
  optionsSearch?: boolean;
  // Factor field to label a `kind` select with, when the stored value is an
  // opaque code (research facility ids). Options then come from the factor
  // catalog instead of the class/subclass map, which carries values only.
  optionsLabelField?: string;
  optionOrder?: string[]; // Explicit ordering of options by value
  appendFromFieldId?: string;
  // Flat configuration (preferred): used by both table and form where relevant
  unit?: string;
  tooltip?: string;
  disable?: boolean;
  sortable?: boolean;
  inputTypeName?: string;
  integer?: boolean;
  editableInline?: boolean;
  readOnly?: boolean;
  readOnlyWhenFilled?: boolean;
  // Display-only: round read-only number inputs to at most N decimals in the form.
  // The underlying form value (and the submitted payload) keeps full precision.
  displayPrecision?: number;
  align?: 'left' | 'right' | 'center';
  ratio?: string;
  icon?: string;
  columnSize?: ColumnSize;
  minColumnWidth?: number;
  maxColumnWidth?: number;
  hideIn?: {
    table?: boolean;
    form?: boolean;
  };
  // Grey out field until the referenced field has a value
  disableUntilField?: string;
  // Conditional visibility based on another field's value
  conditionalVisibility?: ConditionalVisibility;
  // Dynamic ratio based on another field's value
  conditionalRatio?: ConditionalRatio;
  // Numeric bounds selected by another field's value — for a quantity whose
  // meaning changes with its unit (#2007). Mirrors the backend's own table;
  // a value absent from `byValue` keeps the field's static min/max.
  conditionalBounds?: ConditionalBounds;
  // Conditional options filtering based on another field's value
  // Can be a single condition or array of conditions (first match wins)
  conditionalOptions?: ConditionalOptionsConfig;
  // When the specified row field has a value, this editable column renders as read-only text
  readOnlyWhen?: {
    fieldId: string; // check this field on the row
    hasValue: boolean; // true = read-only when field has a value
  };
  // When read-only due to readOnlyWhen, display this other field's value from the row
  readOnlyDisplayField?: string;
  // Whether to translate option labels through i18n. Travel cabin classes
  // only — every factor-sourced label is served by the backend (#2613).
  optionLabelsAreKeys?: boolean;
  // Static-vocabulary select whose labels come from the submodule's loaded
  // taxonomy tree (backend-translated, kind and subkind nodes flattened):
  // headcount sius_code, buildings room_type (#2613).
  optionLabelsFromTaxonomy?: boolean;
}

export interface Submodule {
  id: string;
  type: AllSubmoduleTypes;
  name?: string; // deprecated, use nameKey instead
  nameKey?: string; // i18n key for submodule name
  tableNameKey?: string; // i18n key for table name
  count?: number;
  moduleFields: ModuleField[];
  hasTableTopBar?: boolean;
  hasFormSubtitle?: boolean;
  hasTablePagination?: boolean;
  hasFormAddWithNote?: boolean;
  hasTableAction?: boolean;
  /** Show note button in the table even when data rows are read-only. */
  hasTableNote?: boolean;
  addButtonLabelKey?: string;
  tooltipKey?: string;
  notifyInfoOnAddKey?: string;
  requiredFieldIds?: string[];
  csvTemplateHeaders?: string[];
  // Visualization rendered above the submodule's table. Currently the only
  // supported value is 'trips-map' for the plane/train cards in the
  // Professional Travel module — see SubModuleSection.vue.
  topVisualization?: 'trips-map';
}

export interface ResultBigNumberConfig {
  titleKey: string;
  numberKey: string;
  unit?: string;
  unitKey?: string;
  unitParams?: Record<string, string>;
  comparisonKey?: string;
  comparisonParams?: Record<string, string>;
  comparisonHighlight?: string;
  color?: 'positive' | 'negative' | 'primary' | 'secondary' | 'accent';
  tooltipKey?: string;
}

/** Rows-per-page choices offered by every module table (#2681). */
export const TABLE_PAGE_SIZE_OPTIONS = [10, 20, 50, 100, 200, 1000] as const;
export type TablePageSize = (typeof TABLE_PAGE_SIZE_OPTIONS)[number];
export const DEFAULT_TABLE_PAGE_SIZE: TablePageSize = 20;

export interface ModuleConfig {
  id: string;
  type: string;
  name?: string;
  numberFormatOptions?: Intl.NumberFormatOptions;
  totalFormatter: (value: number | string | null | undefined) => string;
  description?: string;
  hasDescription: boolean;
  hasDescriptionSubtext?: boolean;
  /** Warn that the module total is not comparable with another module (#3399). */
  hasComparabilityNotice?: boolean;
  hasSubmodules: boolean;
  isCollapsible?: boolean;
  uncertainty?: 'high' | 'medium' | 'low';
  formStructure: FormStructure;
  moduleFields?: ModuleField[];
  submodules?: Submodule[];
  threshold?: Threshold;
  tableColumns?: ModuleField[];
  resultBigNumbers?: ResultBigNumberConfig[];
  /** Rows per page of every table in the module; defaults to 20 (#2681). */
  tablePageSize?: TablePageSize;
  /** Hide the rows-per-page selector so the page size cannot change (#2681). */
  tablePageSizeLocked?: boolean;
}
