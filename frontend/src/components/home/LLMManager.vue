<script setup lang="ts">
import { CheckCircle2, Cpu, Pencil, Plus, Trash2 } from 'lucide-vue-next'
import { ref } from 'vue'
import { useGameStore } from '../../stores/gameStore'
import type { LLMConfigItem } from '../../types/game'

const store = useGameStore()

const editingId = ref<string | null>(null)
const formName = ref('')
const formBaseUrl = ref('https://api.deepseek.com/v1')
const formModel = ref('deepseek-chat')
const formApiKey = ref('')
const formTemperature = ref(0.7)
const formActivateNow = ref(true)

const errorMsg = ref<string | null>(null)
const statusMsg = ref<string | null>(null)
const saving = ref(false)

const presets = [
  {
    label: 'DeepSeek',
    name: 'DeepSeek Chat',
    base_url: 'https://api.deepseek.com/v1',
    model: 'deepseek-chat',
  },
  {
    label: 'OpenAI',
    name: 'OpenAI GPT-4o-mini',
    base_url: 'https://api.openai.com/v1',
    model: 'gpt-4o-mini',
  },
  {
    label: '通义千问',
    name: 'Qwen Plus',
    base_url: 'https://dashscope.aliyuncs.com/compatible-mode/v1',
    model: 'qwen-plus',
  },
  {
    label: '本地 Ollama',
    name: 'Ollama Qwen2.5',
    base_url: 'http://127.0.0.1:11434/v1',
    model: 'qwen2.5:7b',
  },
]

function resetForm() {
  editingId.value = null
  formName.value = ''
  formBaseUrl.value = 'https://api.deepseek.com/v1'
  formModel.value = 'deepseek-chat'
  formApiKey.value = ''
  formTemperature.value = 0.7
  formActivateNow.value = true
  errorMsg.value = null
  statusMsg.value = null
}

function applyPreset(p: (typeof presets)[number]) {
  editingId.value = null
  formName.value = p.name
  formBaseUrl.value = p.base_url
  formModel.value = p.model
  if (p.label === '本地 Ollama') {
    formApiKey.value = 'ollama'
  }
}

function startEdit(cfg: LLMConfigItem) {
  editingId.value = cfg.config_id
  formName.value = cfg.name
  formBaseUrl.value = cfg.base_url
  formModel.value = cfg.model
  formApiKey.value = ''
  formTemperature.value = cfg.temperature
  errorMsg.value = null
  statusMsg.value = null
}

async function handleSave() {
  errorMsg.value = null
  statusMsg.value = null
  if (!formName.value.trim() || !formBaseUrl.value.trim() || !formModel.value.trim()) {
    errorMsg.value = '名称、Base URL 与模型名不能为空'
    return
  }
  if (!editingId.value && !formApiKey.value.trim()) {
    errorMsg.value = '新建配置必须填写 API Key（本地 Ollama 可填 ollama）'
    return
  }

  saving.value = true
  try {
    await store.saveLLM(
      {
        name: formName.value.trim(),
        base_url: formBaseUrl.value.trim(),
        model: formModel.value.trim(),
        api_key: formApiKey.value.trim() || undefined,
        temperature: Number(formTemperature.value),
        is_active: formActivateNow.value,
      },
      editingId.value ?? undefined,
    )
    statusMsg.value = editingId.value ? 'LLM 配置已更新' : '新 LLM 配置已保存'
    resetForm()
  } catch (err) {
    errorMsg.value = err instanceof Error ? err.message : '保存失败'
  } finally {
    saving.value = false
  }
}

async function handleActivate(cfg: LLMConfigItem) {
  errorMsg.value = null
  statusMsg.value = null
  try {
    await store.switchLLM(cfg.config_id)
    statusMsg.value = `已切换当前生效模型为「${cfg.name}」(${cfg.model})，下一回合即刻生效`
  } catch (err) {
    errorMsg.value = err instanceof Error ? err.message : '切换失败'
  }
}

async function handleDelete(cfg: LLMConfigItem) {
  errorMsg.value = null
  statusMsg.value = null
  try {
    await store.removeLLM(cfg.config_id)
    if (editingId.value === cfg.config_id) resetForm()
    statusMsg.value = `已删除模型配置「${cfg.name}」`
  } catch (err) {
    errorMsg.value = err instanceof Error ? err.message : '删除失败'
  }
}
</script>

<template>
  <div class="grid gap-5 lg:grid-cols-[1fr_1.15fr]">
    <!-- 左栏：已接入模型列表 -->
    <div class="crpg-panel space-y-3.5 p-5">
      <div class="flex items-center justify-between border-b border-[#e0ceb1]/12 pb-3">
        <h3 class="font-serif-rpg text-base font-bold text-[#f0e5d1]">
          已配置 LLM ({{ store.llmConfigs.length }})
        </h3>
        <button
          type="button"
          class="crpg-btn-ghost inline-flex items-center gap-1.5 px-3 py-1.5 text-xs"
          @click="resetForm"
        >
          <Plus class="h-3.5 w-3.5 text-[#c59f60]" />
          新增模型
        </button>
      </div>

      <div v-if="store.llmConfigs.length === 0" class="py-10 text-center text-xs text-[#7c7265]">
        尚未配置任何 LLM，请在右侧添加你的 OpenAI 兼容 API。
      </div>

      <div class="space-y-2.5">
        <div
          v-for="cfg in store.llmConfigs"
          :key="cfg.config_id"
          class="border p-3.5 transition"
          :class="
            cfg.is_active
              ? 'border-[#4e8f6d]/65 bg-[#14221a]'
              : editingId === cfg.config_id
                ? 'border-[#c59f60]/70 bg-[#221b12]'
                : 'border-[#e0ceb1]/10 bg-[#110f0d] hover:border-[#e0ceb1]/22'
          "
        >
          <div class="flex items-start justify-between gap-2">
            <div class="min-w-0">
              <div class="flex flex-wrap items-center gap-2">
                <Cpu
                  class="h-4 w-4 shrink-0"
                  :class="cfg.is_active ? 'text-[#76c89f]' : 'text-[#8a7f71]'"
                />
                <span class="font-serif-rpg text-sm font-bold text-[#f2e7d3]">{{ cfg.name }}</span>
                <span
                  v-if="cfg.is_active"
                  class="inline-flex items-center gap-1 border border-[#4e8f6d]/55 bg-[#1b3326] px-2 py-0.5 text-[10px] font-semibold text-[#a3dec0]"
                >
                  <CheckCircle2 class="h-3 w-3" />
                  当前生效
                </span>
              </div>
              <div class="font-mono-rpg mt-2 space-y-0.5 text-[11px] text-[#9a8f80]">
                <div>
                  Model: <span class="text-[#e5c78e]">{{ cfg.model }}</span> · Temp:
                  {{ cfg.temperature }}
                </div>
                <div class="truncate">URL: {{ cfg.base_url }}</div>
                <div>Key: {{ cfg.api_key_masked || '未设置' }}</div>
              </div>
            </div>

            <div class="flex shrink-0 items-center gap-1.5">
              <button
                v-if="!cfg.is_active"
                type="button"
                class="border border-[#4e8f6d]/50 bg-[#16271e] px-2.5 py-1 text-xs font-medium text-[#a3dec0] transition hover:bg-[#1e3629]"
                @click="handleActivate(cfg)"
              >
                切换使用
              </button>
              <button
                type="button"
                title="编辑"
                class="crpg-btn-ghost p-1.5"
                @click="startEdit(cfg)"
              >
                <Pencil class="h-3.5 w-3.5" />
              </button>
              <button
                type="button"
                title="删除"
                class="crpg-btn-ghost p-1.5 hover:border-[#c2414b]/60 hover:text-[#f3b6bc]"
                @click="handleDelete(cfg)"
              >
                <Trash2 class="h-3.5 w-3.5" />
              </button>
            </div>
          </div>
        </div>
      </div>
    </div>

    <!-- 右栏：接入 / 编辑模型表单 -->
    <div class="crpg-panel space-y-4 p-5">
      <div class="flex flex-wrap items-center justify-between gap-2 border-b border-[#e0ceb1]/12 pb-3">
        <h3 class="font-serif-rpg text-base font-bold text-[#f0e5d1]">
          {{ editingId ? '编辑 LLM 配置' : '新增 LLM 配置' }}
        </h3>
        <div class="flex flex-wrap gap-1">
          <button
            v-for="p in presets"
            :key="p.label"
            type="button"
            class="crpg-btn-ghost px-2 py-0.5 text-[11px]"
            @click="applyPreset(p)"
          >
            {{ p.label }}
          </button>
        </div>
      </div>

      <div class="space-y-3">
        <label class="block space-y-1">
          <span class="text-xs text-[#9a8f80]">配置名称 *</span>
          <input
            v-model="formName"
            type="text"
            placeholder="例如：DeepSeek V3 / 本地 Ollama"
            class="crpg-input w-full px-3 py-2 text-sm"
          />
        </label>

        <label class="block space-y-1">
          <span class="text-xs text-[#9a8f80]">Base URL (OpenAI 兼容地址) *</span>
          <input
            v-model="formBaseUrl"
            type="text"
            placeholder="https://api.deepseek.com/v1"
            class="crpg-input font-mono-rpg w-full px-3 py-2 text-xs"
          />
        </label>

        <div class="grid gap-3 sm:grid-cols-[1fr_140px]">
          <label class="block space-y-1">
            <span class="text-xs text-[#9a8f80]">模型名称 (Model) *</span>
            <input
              v-model="formModel"
              type="text"
              placeholder="deepseek-chat / gpt-4o-mini"
              class="crpg-input font-mono-rpg w-full px-3 py-2 text-xs"
            />
          </label>
          <label class="block space-y-1">
            <span class="font-mono-rpg text-xs text-[#9a8f80]">
              Temperature ({{ formTemperature }})
            </span>
            <input
              v-model.number="formTemperature"
              type="range"
              min="0"
              max="1.5"
              step="0.1"
              class="mt-2.5 w-full accent-[#c59f60]"
            />
          </label>
        </div>

        <label class="block space-y-1">
          <span class="text-xs text-[#9a8f80]">
            API Key {{ editingId ? '（留空则保持原密钥不变）' : '*' }}
          </span>
          <input
            v-model="formApiKey"
            type="password"
            :placeholder="editingId ? '留空不修改' : 'sk-...'"
            class="crpg-input font-mono-rpg w-full px-3 py-2 text-xs"
          />
        </label>

        <label v-if="!editingId" class="flex items-center gap-2 pt-1 text-xs text-[#cfc5b4]">
          <input v-model="formActivateNow" type="checkbox" class="accent-[#c59f60]" />
          保存后立即切换为当前生效模型
        </label>
      </div>

      <div
        v-if="errorMsg"
        class="border border-[#c2414b]/50 bg-[#261215] px-3 py-2 text-xs text-[#f3b6bc]"
      >
        {{ errorMsg }}
      </div>
      <div
        v-if="statusMsg"
        class="border border-[#4e8f6d]/50 bg-[#14241c] px-3 py-2 text-xs text-[#a3dec0]"
      >
        {{ statusMsg }}
      </div>

      <div class="flex justify-end gap-2 border-t border-[#e0ceb1]/12 pt-3">
        <button
          v-if="editingId"
          type="button"
          class="crpg-btn-ghost px-4 py-2 text-xs"
          @click="resetForm"
        >
          取消编辑
        </button>
        <button
          type="button"
          :disabled="saving"
          class="crpg-btn-brass px-6 py-2 text-xs disabled:opacity-40"
          @click="handleSave"
        >
          {{ saving ? '保存中...' : editingId ? '保存修改' : '添加 LLM 配置' }}
        </button>
      </div>
    </div>
  </div>
</template>
