<script setup lang="ts">
import { computed } from 'vue';
import { useI18n } from 'vue-i18n';
import {
  outlinedArticle,
  outlinedInfo,
} from '@quasar/extras/material-icons-outlined';
import type { Module } from '@/constant/modules';
import { getModuleIconColors } from '@/composables/useModuleIconColors';

// Warns that a module's total cannot be compared with another module's,
// because the two do not share scope or methodology (#3399).
const props = defineProps<{
  module: Module;
  /** Overrides the module's title where the context needs it named. */
  titleKey?: string;
}>();

const { t } = useI18n();

const colors = computed(() => getModuleIconColors(props.module));
const title = computed(() =>
  t(props.titleKey ?? `${props.module}-comparability-notice-title`),
);
const documentationLink = computed(() =>
  t(`${props.module}-documentation-link`),
);
</script>

<template>
  <div
    class="module-comparability-notice"
    data-testid="module-comparability-notice"
    role="note"
    :style="{
      '--notice-bg': colors.bgColorLighter,
      '--notice-accent': colors.buttonTextColor,
    }"
  >
    <q-icon
      :name="outlinedInfo"
      size="20px"
      class="notice-icon notice-accent"
    />
    <p class="text-body2 q-mb-none">
      <strong class="notice-accent">{{ title }}</strong>
      {{ $t(`${module}-comparability-notice-text`) }}
    </p>
    <a
      :href="documentationLink"
      target="_blank"
      rel="noopener noreferrer"
      class="notice-link notice-accent text-caption"
    >
      <q-icon :name="outlinedArticle" size="16px" class="q-mr-xs" />
      {{ $t('module_documentation_title') }}
    </a>
  </div>
</template>

<style scoped lang="scss">
@use '@/css/02-tokens' as tokens;

.module-comparability-notice {
  display: flex;
  align-items: center;
  gap: tokens.$spacing-md;

  // The parent sets the inset so the icon lines up with its own content.
  padding: tokens.$spacing-md var(--notice-padding-x, #{tokens.$spacing-lg});
  background: var(--notice-bg);
}

.notice-accent {
  // The module text color alone is about 3.6:1 on the light background;
  // darkened, it passes the WCAG AA 4.5:1 minimum for body text.
  color: color-mix(in srgb, var(--notice-accent) 60%, black);
}

.notice-icon {
  flex-shrink: 0;
}

// Same look as the module title's "For more information" link (.doc-link);
// only the color follows the notice.
.notice-link {
  display: inline-flex;
  align-items: center;
  margin-left: auto;
  flex-shrink: 0;
  text-decoration: none;

  &:hover {
    text-decoration: underline;
  }
}
</style>
