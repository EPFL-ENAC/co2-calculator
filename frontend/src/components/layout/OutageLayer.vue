<template>
  <!-- Persistent and maximized: it covers the page and traps the focus.
       The page stays mounted under it, so recovery needs no reload (#3218). -->
  <q-dialog
    :model-value="true"
    persistent
    maximized
    transition-show="fade"
    transition-hide="fade"
  >
    <div class="bg-grey-1 flex flex-center q-pa-md" data-testid="outage-layer">
      <div class="col-12 col-md-10 col-lg-8 col-xl-8">
        <q-card bordered flat class="q-px-lg text-center" style="padding: 3rem">
          <div class="column items-center q-gutter-y-xl">
            <div class="column items-center q-gutter-y-md">
              <q-icon :name="outlinedCloudOff" size="lg" color="accent" />
              <div class="text-h4 text-weight-medium text-dark">
                {{ t('outage_title') }}
              </div>
            </div>

            <div class="q-pa-md rounded-borders bg-orange-1">
              <div class="row items-center q-gutter-x-sm justify-center">
                <q-icon :name="outlinedInfo" size="sm" color="orange-8" />
                <p
                  class="text-body1 text-weight-medium text-orange-9 q-ma-none"
                  data-testid="outage-notice"
                >
                  {{ t(outageNoticeKey) }}
                </p>
              </div>
            </div>

            <div class="q-px-lg" style="max-width: 600px">
              <p
                class="text-body1 text-grey-6 q-ma-none"
                data-testid="outage-message"
              >
                {{ t('outage_message') }}
              </p>
            </div>

            <q-btn
              color="accent"
              :label="t('outage_retry')"
              :loading="retrying"
              unelevated
              no-caps
              size="md"
              class="text-weight-medium q-px-xl"
              data-testid="outage-retry"
              @click="retry"
            />
          </div>
        </q-card>
      </div>
    </div>
  </q-dialog>
</template>

<script setup lang="ts">
import {
  outlinedCloudOff,
  outlinedInfo,
} from '@quasar/extras/material-icons-outlined';
import { onMounted, onUnmounted, ref } from 'vue';
import { useI18n } from 'vue-i18n';
import { outageNoticeKey, retryOutage } from '@/api/outage';
import { clearFirstFrame } from '@/boot/first-frame';

// The backend sends Retry-After: 30 with its outage 503.
const AUTO_RETRY_MS = 30_000;

const { t } = useI18n();
const retrying = ref(false);
let timer: ReturnType<typeof setInterval> | undefined;

async function retry() {
  retrying.value = true;
  try {
    // A first navigation that failed drew nothing: start it again.
    if ((await retryOutage()) === 'reload') location.reload();
  } finally {
    retrying.value = false;
  }
}

onMounted(() => {
  // On a cold load the static login title would stay under the layer.
  clearFirstFrame();
  timer = setInterval(() => {
    if (document.visibilityState === 'visible') void retry();
  }, AUTO_RETRY_MS);
});

onUnmounted(() => clearInterval(timer));
</script>
