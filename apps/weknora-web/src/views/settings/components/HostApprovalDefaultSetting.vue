<template>
  <div class="setting-row">
    <div class="setting-info">
      <label>{{ $t('settings.hostApprovalDefault.title') }}</label>
      <p class="desc">{{ $t('settings.hostApprovalDefault.description') }}</p>
    </div>
    <div class="setting-control">
      <t-radio-group :value="mode" :disabled="saving" @change="onChange">
        <t-radio-button v-for="m in HOST_APPROVAL_MODES" :key="m" :value="m">
          {{ $t(`input.hostApprovalMode.${m}`) }}
        </t-radio-button>
      </t-radio-group>
    </div>
  </div>
</template>

<script setup lang="ts">
import { onMounted, ref } from 'vue'
import { MessagePlugin } from 'tdesign-vue-next'
import { useI18n } from 'vue-i18n'
import { getDefaultHostApprovalMode, setDefaultHostApprovalMode } from '@/api/chat/index'
import { HOST_APPROVAL_MODES, parseHostApprovalMode, readModeResponse, type HostApprovalMode } from '@/components/hostApprovalMode'

const { t } = useI18n()
const mode = ref<HostApprovalMode>('ask')
const saving = ref(false)

const nativeApp = () => (window as any).go?.main?.App

async function loadMode() {
  const app = nativeApp()
  if (app?.GetApprovalMode) {
    try {
      mode.value = parseHostApprovalMode(await app.GetApprovalMode())
      return
    } catch {
      // 桌面桥不可用时改走 HTTP
    }
  }
  try {
    mode.value = readModeResponse(await getDefaultHostApprovalMode()).mode
  } catch {
    mode.value = 'ask'
  }
}

onMounted(() => {
  void loadMode()
})

async function onChange(value: unknown) {
  const next = parseHostApprovalMode(value)
  const previous = mode.value
  mode.value = next
  saving.value = true
  try {
    const app = nativeApp()
    if (app?.SetApprovalMode) {
      await app.SetApprovalMode(next)
      return
    }
    const confirmed = readModeResponse(await setDefaultHostApprovalMode(next)).mode
    mode.value = confirmed
  } catch {
    mode.value = previous
    MessagePlugin.error(t('input.hostApprovalMode.switchFailed'))
  } finally {
    saving.value = false
  }
}
</script>

<style scoped lang="less">
@import (reference) '@/components/css/settings-section.less';

.setting-row {
  .setting-row();
}

.setting-info {
  .setting-info();
}

.setting-control {
  .setting-control();
}
</style>
