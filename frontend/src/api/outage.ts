import { HTTPError } from 'ky';
import { ref } from 'vue';

/**
 * Whether the backend is out, for the full-screen outage layer (#3218).
 *
 * - `checking`: one request met a known outage. One `/session` probe decides
 *   whether it was a blip (the toast was the whole event) or an outage.
 * - `down`: the layer covers the page. The page stays mounted under it, so
 *   recovery closes the layer without a reload.
 *
 * No store, i18n or http import here: http.ts imports this file and hands
 * it the probe, so there is no import cycle.
 */
export type OutageState = 'none' | 'checking' | 'down';

/** After recovery: close the layer, or reload when nothing was ever drawn. */
export type OutageRecovery = 'close' | 'reload';

/** The notice for a failure that names no service (a 500, no network). */
export const UNKNOWN_OUTAGE_NOTICE = 'outage_unknown_notice';

export const outageState = ref<OutageState>('none');
export const outageNoticeKey = ref(UNKNOWN_OUTAGE_NOTICE);
export const outageRecovery = ref<OutageRecovery>('close');

type ProbeResult = 'answered' | 'outage' | 'no_answer';

let sendProbe: (() => Promise<unknown>) | null = null;
let inflight: Promise<ProbeResult> | null = null;

export function configureOutageProbe(send: () => Promise<unknown>): void {
  sendProbe = send;
}

// Only an answer closes the layer and only a 503 opens it: a timeout, a 500
// or no network leaves the state as it is.
async function classify(send: () => Promise<unknown>): Promise<ProbeResult> {
  try {
    await send();
    return 'answered';
  } catch (error: unknown) {
    if (!(error instanceof HTTPError)) return 'no_answer';
    if (error.response.status === 401) return 'answered';
    if (error.response.status === 503) return 'outage';
    return 'no_answer';
  }
}

/** One probe at a time, shared by the confirm step, Retry and the timer. */
function probe(): Promise<ProbeResult> {
  if (!sendProbe) throw new Error('The outage probe is not configured');
  inflight ??= classify(sendProbe).finally(() => {
    inflight = null;
  });
  return inflight;
}

/**
 * Show the layer now. A guard calls this when the first navigation failed:
 * the screen under the layer is blank, so recovery reloads the page.
 */
export function openOutage(
  noticeKey: string,
  recovery: OutageRecovery = 'close',
): void {
  // The first report names the service: a later generic one keeps it.
  if (outageState.value === 'none') outageNoticeKey.value = noticeKey;
  if (recovery === 'reload') outageRecovery.value = 'reload';
  outageState.value = 'down';
}

/**
 * A request met a known outage mid-session. One pool timeout on one pod
 * answers the same 503, so the layer opens only if the probe fails too.
 * Resolves to true when the layer opened. Returns null when an outage is
 * already being handled: one toast per outage, not one per request.
 */
export function confirmOutage(noticeKey: string): Promise<boolean> | null {
  if (outageState.value !== 'none') return null;
  outageNoticeKey.value = noticeKey;
  outageState.value = 'checking';
  return probe().then((result) => {
    // A guard may have opened the layer while the probe ran.
    if (outageState.value === 'checking') {
      outageState.value = result === 'outage' ? 'down' : 'none';
    }
    return outageState.value === 'down';
  });
}

/**
 * Probe again. Returns the recovery to apply once the backend answers, or
 * null while it is still out.
 */
export async function retryOutage(): Promise<OutageRecovery | null> {
  if ((await probe()) !== 'answered') return null;
  const recovery = outageRecovery.value;
  outageState.value = 'none';
  outageRecovery.value = 'close';
  return recovery;
}
