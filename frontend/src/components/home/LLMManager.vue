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
  <div class="grid gap-8 lg:grid-cols-[1fr_1.15fr] lg:divide-x-2 lg:divide-[#1a1c2c]/20">
    <!-- 左栏：已配置模型列表 -->
    <div class="space-y-3">
      <div class="flex items-center justify-between border-b-2 border-[#1a1c2c] pb-3">
        <h3 class="font-serif-rpg text-base font-bold text-[#1a1c2c]">
          模型列表 ({{ store.llmConfigs.length }})
        </h3>
        <button
          type="button"
          class="crpg-btn-ghost inline-flex items-center gap-1.5 px-3 py-1.5 text-xs"
          @click="resetForm"
        >
          <Plus class="h-3.5 w-3.5" />
          新增
        </button>
      </div>

      <div v-if="store.llmConfigs.length === 0" class="py-10 text-center text-xs text-[#1a1c2c]/45">
        尚未配置模型
      </div>

      <div class="divide-y-2 divide-[#1a1c2c]/20">
        <div
          v-for="cfg in store.llmConfigs"
          :key="cfg.config_id"
          class="border-l-4 py-3.5 pl-3.5 pr-1"
          :class="
            cfg.is_active
              ? 'border-l-[#00e436] bg-white'
              : editingId === cfg.config_id
                ? 'border-l-[#29adff] bg-white'
                : 'border-l-transparent hover:bg-[#ffec27]/40'
          "
        >
          <div class="flex items-start justify-between gap-2">
            <div class="min-w-0">
              <div class="flex flex-wrap items-center gap-2">
                <Cpu class="h-4 w-4 shrink-0 text-[#ff004d]" />
                <span class="font-serif-rpg text-sm font-bold text-[#1a1c2c]">{{ cfg.name }}</span>
                <span
                  v-if="cfg.is_active"
                  class="inline-flex items-center gap-1 bg-[#00e436] px-1.5 py-0.5 text-[11px] font-bold text-[#1a1c2c]"
                >
                  <CheckCircle2 class="h-3 w-3" />
                  使用中
                </span>
              </div>
              <div class="font-mono-rpg mt-1.5 space-y-0.5 text-[11px] text-[#1a1c2c]/60">
                <div>
                  {{ cfg.model }} · Temp {{ cfg.temperature }}
                </div>
                <div class="truncate">{{ cfg.base_url }}</div>
                <div>Key: {{ cfg.api_key_masked || '未设置' }}</div>
              </div>
            </div>

            <div class="flex shrink-0 items-center gap-2">
              <button
                v-if="!cfg.is_active"
                type="button"
                class="crpg-btn-ghost px-2.5 py-1 text-xs"
                @click="handleActivate(cfg)"
              >
                切换
              </button>
              <button
                type="button"
                title="编辑"
                class="border-2 border-[#1a1c2c] bg-white p-1.5 text-[#1a1c2c] shadow-[2px_2px_0_#1a1c2c] hover:bg-[#29adff] hover:text-white active:translate-x-[2px] active:translate-y-[2px] active:shadow-none"
                @click="startEdit(cfg)"
              >
                <Pencil class="h-3.5 w-3.5" />
              </button>
              <button
                type="button"
                title="删除"
                class="border-2 border-[#1a1c2c] bg-white p-1.5 text-[#1a1c2c] shadow-[2px_2px_0_#1a1c2c] hover:bg-[#ff004d] hover:text-white active:translate-x-[2px] active:translate-y-[2px] active:shadow-none"
                @click="handleDelete(cfg)"
              >
                <Trash2 class="h-3.5 w-3.5" />
              </button>
            </div>
          </div>
        </div>
      </div>
    </div>

    <!-- 右栏：编辑表单 -->
    <div class="space-y-4 lg:pl-8">
      <div class="flex flex-wrap items-center justify-between gap-2 border-b-2 border-[#1a1c2c] pb-3">
        <h3 class="font-serif-rpg text-base font-bold text-[#1a1c2c]">
          {{ editingId ? '编辑模型' : '新增模型' }}
        </h3>
        <div class="flex flex-wrap gap-2">
          <button
            v-for="p in presets"
            :key="p.label"
            type="button"
            class="border-2 border-[#1a1c2c] bg-white px-2 py-0.5 text-[11px] text-[#1a1c2c] shadow-[2px_2px_0_#1a1c2c] hover:bg-[#29adff] hover:text-white active:translate-x-[2px] active:translate-y-[2px] active:shadow-none"
            @click="applyPreset(p)"
          >
            {{ p.label }}
          </button>
        </div>
      </div>

      <div class="space-y-3">
        <label class="block space-y-1">
          <span class="text-xs text-[#1a1c2c]/60">配置名称 *</span>
          <input
            v-model="formName"
            type="text"
            placeholder="例如：DeepSeek Chat"
            class="crpg-input w-full px-3 py-2 text-sm"
          />
        </label>

        <label class="block space-y-1">
          <span class="text-xs text-[#1a1c2c]/60">Base URL *</span>
          <input
            v-model="formBaseUrl"
            type="text"
            placeholder="https://api.deepseek.com/v1"
            class="crpg-input font-mono-rpg w-full px-3 py-2 text-xs"
          />
        </label>

        <div class="grid gap-3 sm:grid-cols-[1fr_140px]">
          <label class="block space-y-1">
            <span class="text-xs text-[#1a1c2c]/60">模型名称 *</span>
            <input
              v-model="formModel"
              type="text"
              placeholder="deepseek-chat / gpt-4o-mini"
              class="crpg-input font-mono-rpg w-full px-3 py-2 text-xs"
            />
          </label>
          <label class="block space-y-1">
            <span class="font-mono-rpg text-xs text-[#1a1c2c]/60">
              Temperature ({{ formTemperature }})
            </span>
            <input
              v-model.number="formTemperature"
              type="range"
              min="0"
              max="1.5"
              step="0.1"
              class="mt-2.5 w-full accent-[#ff004d]"
            />
          </label>
        </div>

        <label class="block space-y-1">
          <span class="text-xs text-[#1a1c2c]/60">
            API Key {{ editingId ? '（留空则保持不变）' : '*' }}
          </span>
          <input
            v-model="formApiKey"
            type="password"
            :placeholder="editingId ? '留空不修改' : 'sk-...'"
            class="crpg-input font-mono-rpg w-full px-3 py-2 text-xs"
          />
        </label>

        <label v-if="!editingId" class="flex items-center gap-2 pt-1 text-xs text-[#1a1c2c]">
          <input v-model="formActivateNow" type="checkbox" class="accent-[#ff004d]" />
          保存后立即切换使用
        </label>
      </div>

      <div
        v-if="errorMsg"
        class="border-4 border-[#ff004d] bg-white px-3 py-2 text-xs font-bold text-[#ff004d]"
      >
        {{ errorMsg }}
      </div>
      <div
        v-if="statusMsg"
        class="border-4 border-[#00e436] bg-white px-3 py-2 text-xs font-bold text-[#1a1c2c]"
      >
        {{ statusMsg }}
      </div>

      <div class="flex justify-end gap-3 border-t-2 border-[#1a1c2c] pt-3">
        <button
          v-if="editingId"
          type="button"
          class="crpg-btn-ghost px-4 py-2 text-xs"
          @click="resetForm"
        >
          取消
        </button>
        <button
          type="button"
          :disabled="saving"
          class="crpg-btn-brass px-6 py-2 text-xs disabled:opacity-40"
          @click="handleSave"
        >
          {{ saving ? '保存中...' : editingId ? '保存修改' : '添加模型' }}
        </button>
      </div>
    </div>
  </div>
</template>
