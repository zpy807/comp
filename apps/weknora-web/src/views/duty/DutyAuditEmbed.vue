<script setup lang="ts">
import { computed } from 'vue'
import { useRoute } from 'vue-router'

const route = useRoute()

const DUTY_PAGES = new Set([
  'scenes',
  'batches',
  'workbench',
  'reports',
  'assign',
  'improve',
])

const page = computed(() => {
  const raw = String(route.params.page || 'batches')
  // 旧「工作台 / 难定责」入口并入审核页
  if (raw === 'workbench' || raw === 'assign') return 'batches'
  return DUTY_PAGES.has(raw) ? raw : 'batches'
})

const dutyUrl = computed(() => {
  // 同源挂载：与 WeKnora 同一端口的 /duty.html，不再依赖第二个 Vite。
  const raw = (import.meta as { env?: Record<string, string | undefined> }).env?.VITE_DUTY_WEB_URL
  const base = (raw || '/duty.html').trim()
  try {
    const url = new URL(base, window.location.origin)
    url.searchParams.set('page', page.value)
    return url.toString()
  } catch {
    const sep = base.includes('?') ? '&' : '?'
    return `${base}${sep}page=${encodeURIComponent(page.value)}`
  }
})
</script>

<template>
  <div class="duty-embed">
    <iframe
      class="duty-embed__frame"
      :src="dutyUrl"
      :title="`职责审核 · ${page}`"
      allow="clipboard-read; clipboard-write"
    />
  </div>
</template>

<style scoped>
.duty-embed {
  display: flex;
  flex: 1;
  flex-direction: column;
  min-height: 0;
  height: 100%;
  background: var(--td-bg-color-page, #f5f5f5);
}

.duty-embed__frame {
  flex: 1;
  width: 100%;
  border: 0;
  min-height: 0;
  background: #fff;
}
</style>
