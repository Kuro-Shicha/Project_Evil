<script setup lang="ts">
import { FileText, RotateCcw, Save } from 'lucide-vue-next'
import { onMounted, ref } from 'vue'
import {
  fetchNarratorPrompt,
  resetNarratorPrompt,
  saveNarratorPrompt,
} from '../../api/client'

const promptText = ref('')
const isCustom = ref(false)
const loading = ref(false)
const saving = ref(false)
const statusMsg = ref<string | null>(null)
const errorMsg = ref<string | null>(null)

const stylePresets = [
  {
    label: '冷硬写实（默认）',
    content: `你是 TRPG 主持人，负责根据【真实执行结果】与【当前节点状态】用中文写出本回合发生的事实。

写作要求（严格遵守）：
1. 忠实反映真实骰点、伤害、血量和生死结果，绝不篡改数值；若动作被规则拦截，直接说明原因。
2. 只写具体动作、物理细节和环境反馈（声音、触感、动作结果），用短句，控制在 50~110 字。
3. 禁用浮夸比喻、翻译腔、结尾反问与列选项菜单。
4. 交代完本回合的直接后果就干脆结束。`,
  },
  {
    label: '白描武侠',
    content: `你是跑团说书人，以传统武侠白描笔法交代本回合的招式与结果。

写作要求：
1. 严格依照系统给出的真实判定与血量变化落笔，不可虚构胜负。
2. 善用短句与动词，描写兵器交锋、身法起落与气血变化，控制在 50~110 字。
3. 禁止现代网络词、翻译腔与结尾发问。`,
  },
  {
    label: '调查记录体',
    content: `你以冷静的田野调查记录口吻，按事实记述本回合的探索与遭遇。

写作要求：
1. 严格依据系统给出的真实判定、伤势与物品变动记录，不得篡改。
2. 保持客观克制，聚焦细节线索、时间流逝与异常迹象，50~110 字。
3. 禁止煽情修辞、结尾提问与给玩家列选项。`,
  },
]

async function loadPrompt() {
  loading.value = true
  errorMsg.value = null
  try {
    const data = await fetchNarratorPrompt()
    promptText.value = data.prompt
    isCustom.value = data.is_custom
  } catch (err) {
    errorMsg.value = err instanceof Error ? err.message : '加载失败'
  } finally {
    loading.value = false
  }
}

async function handleSave() {
  errorMsg.value = null
  statusMsg.value = null
  saving.value = true
  try {
    const data = await saveNarratorPrompt(promptText.value)
    promptText.value = data.prompt
    isCustom.value = data.is_custom
    statusMsg.value = '叙事提示词已保存，下一回合立即生效。'
  } catch (err) {
    errorMsg.value = err instanceof Error ? err.message : '保存失败'
  } finally {
    saving.value = false
  }
}

async function handleReset() {
  errorMsg.value = null
  statusMsg.value = null
  saving.value = true
  try {
    const data = await resetNarratorPrompt()
    promptText.value = data.prompt
    isCustom.value = data.is_custom
    statusMsg.value = '已恢复系统默认叙事提示词。'
  } catch (err) {
    errorMsg.value = err instanceof Error ? err.message : '恢复失败'
  } finally {
    saving.value = false
  }
}

onMounted(() => {
  loadPrompt()
})
</script>

<template>
  <section class="space-y-4 rounded-2xl border border-stone-800 bg-stone-950/80 p-5">
    <div class="flex flex-wrap items-center justify-between gap-2 border-b border-stone-800 pb-3">
      <div class="flex items-center gap-2">
        <FileText class="h-4 w-4 text-amber-400" />
        <h3 class="font-serif-rpg text-base font-bold text-amber-100">
          DM 叙事提示词
        </h3>
        <span
          class="rounded-md border px-2 py-0.5 text-[11px]"
          :class="
            isCustom
              ? 'border-amber-500/40 bg-amber-500/15 text-amber-200'
              : 'border-stone-700 bg-stone-900 text-stone-400'
          "
        >
          {{ isCustom ? '自定义生效中' : '系统默认' }}
        </span>
      </div>

      <div class="flex flex-wrap items-center gap-1.5">
        <span class="text-[11px] text-stone-500">文风参考：</span>
        <button
          v-for="p in stylePresets"
          :key="p.label"
          type="button"
          class="rounded-md border border-stone-700 bg-stone-900 px-2.5 py-1 text-[11px] text-stone-300 hover:border-amber-500/50 hover:text-amber-200"
          @click="promptText = p.content"
        >
          {{ p.label }}
        </button>
      </div>
    </div>

    <p class="text-xs text-stone-400">
      此处仅控制 DM 输出剧情的语气、字数与文风。底层规则路由、掷骰判定与数值边界由系统锁定，不会被此处修改影响。
    </p>

    <textarea
      v-model="promptText"
      :disabled="loading"
      rows="12"
      placeholder="输入 DM 叙事提示词..."
      class="w-full rounded-xl border border-stone-700 bg-[#0b0a0d] p-3.5 font-mono text-xs leading-6 text-stone-200 outline-none focus:border-amber-500"
    />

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

    <div class="flex flex-wrap items-center justify-between gap-2 border-t border-stone-800 pt-3">
      <span class="font-mono text-xs text-stone-500">
        当前字数：{{ promptText.trim().length }} / 4000
      </span>

      <div class="flex items-center gap-2">
        <button
          type="button"
          :disabled="saving || loading"
          class="inline-flex items-center gap-1.5 rounded-xl border border-stone-700 bg-stone-900 px-4 py-2 text-xs text-stone-300 hover:border-amber-500/50 hover:text-amber-200 disabled:opacity-40"
          @click="handleReset"
        >
          <RotateCcw class="h-3.5 w-3.5" />
          恢复默认
        </button>
        <button
          type="button"
          :disabled="saving || loading || promptText.trim().length < 10"
          class="inline-flex items-center gap-1.5 rounded-xl bg-gradient-to-r from-amber-600 to-amber-500 px-5 py-2 text-xs font-bold text-stone-950 hover:from-amber-500 hover:to-amber-400 disabled:opacity-40"
          @click="handleSave"
        >
          <Save class="h-3.5 w-3.5" />
          {{ saving ? '保存中...' : '保存叙事提示词' }}
        </button>
      </div>
    </div>
  </section>
</template>
