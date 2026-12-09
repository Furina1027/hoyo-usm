/** 全局状态：设置/主题、环境报告、任务轮询、外部文件暂存。 */

import { computed, reactive, ref } from 'vue'
import { api, type EnvReport, type Settings, type TaskSummary } from './api'

/* ---------------- 设置与主题 ---------------- */

export const settings = ref<Settings | null>(null)

export async function loadSettings(): Promise<Settings> {
  settings.value = await api.settingsGet()
  applyTheme(settings.value.theme)
  return settings.value
}

export async function patchSettings(patch: Partial<Settings>) {
  await api.settingsPut(patch)
  if (settings.value) Object.assign(settings.value, patch)
  if (patch.theme) applyTheme(patch.theme)
}

const media = window.matchMedia('(prefers-color-scheme: dark)')
let currentTheme: string = 'dark'
media.addEventListener('change', () => { if (currentTheme === 'system') applyTheme('system') })

export function applyTheme(theme: string) {
  currentTheme = theme || 'dark'
  const dark = currentTheme === 'system' ? media.matches : currentTheme !== 'light'
  document.documentElement.classList.toggle('dark', dark)
}

/* ---------------- 环境报告（总览/侧栏共用） ---------------- */

export const env = ref<EnvReport | null>(null)
export const envLoading = ref(false)
let envPromise: Promise<void> | null = null

export function loadEnv(refresh = false): Promise<void> {
  if (envPromise && !refresh) return envPromise
  envLoading.value = true
  envPromise = api.env(refresh)
    .then((r) => { env.value = r })
    .finally(() => { envLoading.value = false; envPromise = null })
  return envPromise
}

/* ---------------- 任务轮询 ---------------- */

export const tasks = ref<TaskSummary[]>([])
/** 连续多次轮询失败 → 判定本地服务已断开（界面给常驻提示）。 */
export const backendDown = ref(false)
let pollFails = 0
export const activeTask = computed(() => tasks.value.find(t => t.status === 'running'))
export const queuedTasks = computed(() => tasks.value.filter(t => t.status === 'queued'))
export const busyCount = computed(() => tasks.value.filter(t => t.status === 'running' || t.status === 'queued').length)

const finishListeners = new Set<(t: TaskSummary) => void>()
export function onTaskFinished(fn: (t: TaskSummary) => void) {
  finishListeners.add(fn)
  return () => finishListeners.delete(fn)
}

let pollTimer: number | undefined
let pollBusy = false

export async function refreshTasks() {
  if (pollBusy) return
  pollBusy = true
  try {
    const prev = new Map(tasks.value.map(t => [t.id, t.status]))
    const r = await api.tasks()
    pollFails = 0
    backendDown.value = false
    tasks.value = r.tasks
    for (const t of r.tasks) {
      const was = prev.get(t.id)
      if ((was === 'running' || was === 'queued') && !['running', 'queued'].includes(t.status))
        finishListeners.forEach(fn => fn(t))
    }
  } catch {
    // 单次失败可能是瞬时抖动；连续 3 次才认定服务已断开
    if (++pollFails >= 3) backendDown.value = true
  } finally {
    pollBusy = false
  }
  schedulePoll()
}

function schedulePoll() {
  window.clearTimeout(pollTimer)
  // 有任务时 1.5s（逐文件进度由 TasksView 的 events 增量拉取，不靠这里），
  // 空闲时 5s
  pollTimer = window.setTimeout(refreshTasks, busyCount.value ? 1500 : 5000)
}

/* ---------------- 外部文件暂存（拖拽 / 选择） ---------------- */

export const staged = reactive<{ paths: string[] }>({ paths: [] })

export function stagePaths(paths: string[]) {
  const set = new Set(staged.paths)
  for (const p of paths) set.add(p)
  staged.paths = [...set]
}
