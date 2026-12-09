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
  formApiKey.value = '' // 留空表示保留原 Key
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
  <div class="grid gap-4 lg:grid-cols-[1fr_1.15fr]">
    <!-- 左侧：已配置模型列表 + 一键切换 -->
    <div class="space-y-3 rounded-2xl border border-stone-800 bg-stone-950/80 p-4">
      <div class="flex items-center justify-between">
        <h3 class="font-serif-rpg text-base font-bold text-amber-100">
          已配置 LLM ({{ store.llmConfigs.length }})
        </h3>
        <button
          type="button"
          class="inline-flex items-center gap-1 rounded-lg border border-amber-500/40 bg-amber-500/15 px-2.5 py-1 text-xs text-amber-200 hover:bg-amber-500/25"
          @click="resetForm"
        >
          <Plus class="h-3.5 w-3.5" />
          新增模型
        </button>
      </div>

      <div v-if="store.llmConfigs.length === 0" class="py-8 text-center text-xs text-stone-500">
        尚未配置任何 LLM，请在右侧添加你的 OpenAI 兼容 API。
      </div>

      <div class="space-y-2.5">
        <div
          v-for="cfg in store.llmConfigs"
          :key="cfg.config_id"
          class="rounded-xl border p-3.5 transition"
          :class="
            cfg.is_active
              ? 'border-emerald-500/60 bg-emerald-500/10'
              : 'border-stone-800 bg-stone-900/60 hover:border-stone-700'
          "
        >
          <div class="flex items-start justify-between gap-2">
            <div>
              <div class="flex items-center gap-2">
                <Cpu
                  class="h-4 w-4"
                  :class="cfg.is_active ? 'text-emerald-400' : 'text-stone-400'"
                />
                <span class="text-sm font-bold text-stone-100">{{ cfg.name }}</span>
                <span
                  v-if="cfg.is_active"
                  class="inline-flex items-center gap-1 rounded-full bg-emerald-500/20 px-2 py-0.5 text-[10px] font-semibold text-emerald-300"
                >
                  <CheckCircle2 class="h-3 w-3" />
                  当前生效
                </span>
              </div>
              <div class="mt-1.5 space-y-0.5 font-mono text-[11px] text-stone-400">
                <div>Model: <span class="text-amber-200">{{ cfg.model }}</span> · Temp: {{ cfg.temperature }}</div>
                <div class="truncate">URL: {{ cfg.base_url }}</div>
                <div>Key: {{ cfg.api_key_masked || '未设置' }}</div>
              </div>
            </div>

            <div class="flex items-center gap-1.5">
              <button
                v-if="!cfg.is_active"
                type="button"
                class="rounded-lg border border-emerald-500/50 bg-emerald-500/15 px-2.5 py-1 text-xs font-medium text-emerald-200 hover:bg-emerald-500/25"
                @click="handleActivate(cfg)"
              >
                切换使用
              </button>
              <button
                type="button"
                title="编辑"
                class="rounded-lg border border-stone-700 p-1.5 text-stone-300 hover:border-amber-500/50 hover:text-amber-200"
                @click="startEdit(cfg)"
              >
                <Pencil class="h-3.5 w-3.5" />
              </button>
              <button
                type="button"
                title="删除"
                class="rounded-lg border border-stone-700 p-1.5 text-stone-400 hover:border-rose-500/50 hover:text-rose-300"
                @click="handleDelete(cfg)"
              >
                <Trash2 class="h-3.5 w-3.5" />
              </button>
            </div>
          </div>
        </div>
      </div>
    </div>

    <!-- 右侧：新增 / 编辑 LLM 表单 -->
    <div class="space-y-4 rounded-2xl border border-stone-800 bg-stone-950/80 p-4">
      <div class="flex flex-wrap items-center justify-between gap-2 border-b border-stone-800 pb-2.5">
        <h3 class="font-serif-rpg text-base font-bold text-stone-100">
          {{ editingId ? '编辑 LLM 配置' : '新增 LLM 配置' }}
        </h3>
        <div class="flex flex-wrap gap-1">
          <button
            v-for="p in presets"
            :key="p.label"
            type="button"
            class="rounded-md border border-stone-700 bg-stone-900 px-2 py-0.5 text-[11px] text-stone-300 hover:border-amber-500/50 hover:text-amber-200"
            @click="applyPreset(p)"
          >
            {{ p.label }}
          </button>
        </div>
      </div>

      <div class="space-y-3">
        <label class="block space-y-1">
          <span class="text-xs text-stone-400">配置名称 *</span>
          <input
            v-model="formName"
            type="text"
            placeholder="例如：DeepSeek V3 / 本地 Ollama"
            class="w-full rounded-xl border border-stone-700 bg-stone-900 px-3 py-2 text-sm text-stone-100 outline-none focus:border-amber-500"
          />
        </label>

        <label class="block space-y-1">
          <span class="text-xs text-stone-400">Base URL (OpenAI 兼容地址) *</span>
          <input
            v-model="formBaseUrl"
            type="text"
            placeholder="https://api.deepseek.com/v1"
            class="w-full rounded-xl border border-stone-700 bg-stone-900 px-3 py-2 font-mono text-xs text-stone-100 outline-none focus:border-amber-500"
          />
        </label>

        <div class="grid gap-3 sm:grid-cols-[1fr_130px]">
          <label class="block space-y-1">
            <span class="text-xs text-stone-400">模型名称 (Model) *</span>
            <input
              v-model="formModel"
              type="text"
              placeholder="deepseek-chat / gpt-4o-mini"
              class="w-full rounded-xl border border-stone-700 bg-stone-900 px-3 py-2 font-mono text-xs text-stone-100 outline-none focus:border-amber-500"
            />
          </label>
          <label class="block space-y-1">
            <span class="text-xs text-stone-400">Temperature ({{ formTemperature }})</span>
            <input
              v-model.number="formTemperature"
              type="range"
              min="0"
              max="1.5"
              step="0.1"
              class="mt-2.5 w-full accent-amber-500"
            />
          </label>
        </div>

        <label class="block space-y-1">
          <span class="text-xs text-stone-400">
            API Key {{ editingId ? '（留空则保持原密钥不变）' : '*' }}
          </span>
          <input
            v-model="formApiKey"
            type="password"
            :placeholder="editingId ? '留空不修改' : 'sk-...'"
            class="w-full rounded-xl border border-stone-700 bg-stone-900 px-3 py-2 font-mono text-xs text-stone-100 outline-none focus:border-amber-500"
          />
        </label>

        <label v-if="!editingId" class="flex items-center gap-2 text-xs text-stone-300">
          <input v-model="formActivateNow" type="checkbox" class="accent-amber-500" />
          保存后立即切换为当前生效模型
        </label>
      </div>

      <div
        v-if="errorMsg"
        class="rounded-xl border border-rose-500/40 bg-rose-500/15 px-3 py-2 text-xs text-rose-200"
      >
        {{ errorMsg }}
      </div>
      <div
        v-if="statusMsg"
        class="rounded-xl border border-emerald-500/40 bg-emerald-500/15 px-3 py-2 text-xs text-emerald-200"
      >
        {{ statusMsg }}
      </div>

      <div class="flex justify-end gap-2">
        <button
          v-if="editingId"
          type="button"
          class="rounded-xl border border-stone-700 px-4 py-2 text-xs text-stone-300 hover:bg-stone-800"
          @click="resetForm"
        >
          取消编辑
        </button>
        <button
          type="button"
          :disabled="saving"
          class="rounded-xl bg-gradient-to-r from-amber-600 to-amber-500 px-5 py-2 text-xs font-bold text-stone-950 hover:from-amber-500 hover:to-amber-400 disabled:opacity-40"
          @click="handleSave"
        >
          {{ saving ? '保存中...' : editingId ? '保存修改' : '添加 LLM 配置' }}
        </button>
      </div>
    </div>
  </div>
</template>
