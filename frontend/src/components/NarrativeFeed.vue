<script setup lang="ts">
import { BookOpen, Loader2, Send, Sparkles } from 'lucide-vue-next'
import { computed, nextTick, ref, watch } from 'vue'
import { useGameStore } from '../stores/gameStore'
import RollAndDiffPanel from './RollAndDiffPanel.vue'

const store = useGameStore()
const inputText = ref('')
const scrollRef = ref<HTMLElement | null>(null)

// 仅作灵感提示，绝不限制玩家自由输入
const inspirationHints = computed(() => {
  const type = store.snapshot?.current_node?.node_type
  if (type === 'town') {
    return ['在壁炉边休整恢复体力', '向酒馆老板打听迷雾森林的传闻', '前往迷雾森林']
  }
  if (type === 'event') {
    return ['我用火把尝试烧掉面前的毒藤', '屏住呼吸从藤蔓缝隙钻过去', '前往阴暗山洞']
  }
  if (type === 'combat') {
    return ['我挥剑正面劈向洞穴哥布林', '我绕到哥布林背后发动敏捷偷袭', '用魔力凝聚火球砸向它']
  }
  return ['观察四周环境']
})

function scrollToBottom() {
  nextTick(() => {
    if (scrollRef.value) {
      scrollRef.value.scrollTop = scrollRef.value.scrollHeight
    }
  })
}

watch(
  () => store.feed.map((i) => `${i.id}:${i.text.length}:${i.rolls?.length ?? 0}`).join('|'),
  () => scrollToBottom(),
)

async function handleSubmit() {
  const val = inputText.value.trim()
  if (!val || store.isStreaming) return
  inputText.value = ''
  await store.sendAction(val)
}

function useHint(hint: string) {
  if (store.isStreaming) return
  inputText.value = hint
  handleSubmit()
}
</script>

<template>
  <section
    class="flex min-h-0 flex-1 flex-col overflow-hidden rounded-2xl border border-stone-800/90 bg-stone-950/80 backdrop-blur-md"
  >
    <!-- 顶部栏 -->
    <div class="flex items-center justify-between border-b border-stone-800/80 px-4 py-2.5">
      <div class="flex items-center gap-2 text-xs font-semibold tracking-wider text-stone-300">
        <BookOpen class="h-4 w-4 text-amber-400" />
        冒险日志 · 地下城主叙事
      </div>
      <span v-if="store.isStreaming" class="flex items-center gap-1.5 text-xs text-amber-300">
        <Loader2 class="h-3.5 w-3.5 animate-spin" />
        DM 正在裁决并编织剧情...
      </span>
    </div>

    <!-- 叙事流 -->
    <div ref="scrollRef" class="flex-1 space-y-4 overflow-y-auto p-4">
      <div v-for="item in store.feed" :key="item.id">
        <!-- 系统消息 -->
        <div
          v-if="item.role === 'system'"
          class="my-2 flex items-center justify-center text-xs text-stone-500"
        >
          <span class="rounded-full border border-stone-800 bg-stone-900/70 px-3 py-1">
            {{ item.text }}
          </span>
        </div>

        <!-- 玩家行动 -->
        <div v-else-if="item.role === 'player'" class="flex justify-end">
          <div
            class="max-w-[82%] rounded-2xl rounded-tr-sm border border-amber-500/35 bg-amber-500/15 px-4 py-2.5 text-sm text-amber-100"
          >
            <div class="mb-0.5 text-[10px] text-amber-300/70">你 · {{ item.timestamp }}</div>
            <p class="leading-relaxed">{{ item.text }}</p>
          </div>
        </div>

        <!-- DM 叙事 + 🎲 判定卡片 + 📊 属性变化 -->
        <div v-else class="flex justify-start">
          <div
            class="w-full max-w-[94%] rounded-2xl rounded-tl-sm border border-stone-800 bg-stone-900/65 px-4 py-3.5"
          >
            <div class="mb-2 flex items-center gap-1.5 text-[11px] text-stone-400">
              <Sparkles class="h-3.5 w-3.5 text-amber-400" />
              <span class="font-semibold text-amber-200/90">地下城主 (DM)</span>
              <span>· {{ item.timestamp }}</span>
            </div>

            <RollAndDiffPanel
              :rolls="item.rolls"
              :state-changes="item.stateChanges"
              :rule-error="item.ruleError"
            />

            <p class="font-serif-rpg whitespace-pre-wrap text-[15px] leading-7 text-stone-200">
              {{ item.text }}
              <span
                v-if="item.streaming"
                class="ml-0.5 inline-block h-4 w-1.5 animate-pulse bg-amber-400 align-middle"
              />
            </p>
          </div>
        </div>
      </div>
    </div>

    <!-- 底部自由输入区 -->
    <div class="border-t border-stone-800/90 bg-stone-950/90 p-3.5">
      <!-- 灵感参考（点击即发，也可完全自由输入） -->
      <div class="mb-2.5 flex flex-wrap items-center gap-1.5">
        <span class="text-[11px] text-stone-500">行动灵感：</span>
        <button
          v-for="hint in inspirationHints"
          :key="hint"
          type="button"
          :disabled="store.isStreaming"
          class="rounded-full border border-stone-800 bg-stone-900/90 px-2.5 py-1 text-[11px] text-stone-300 transition hover:border-amber-500/50 hover:text-amber-200 disabled:opacity-40"
          @click="useHint(hint)"
        >
          {{ hint }}
        </button>
      </div>

      <form class="flex gap-2" @submit.prevent="handleSubmit">
        <input
          v-model="inputText"
          type="text"
          :disabled="store.isStreaming"
          placeholder="自由输入任何你想做的事（例如：爬到树上侦察、用火把烧毒藤、绕后偷袭哥布林）..."
          class="flex-1 rounded-xl border border-stone-700/90 bg-stone-900 px-4 py-2.5 text-sm text-stone-100 placeholder-stone-500 outline-none transition focus:border-amber-500/70 focus:ring-2 focus:ring-amber-500/20 disabled:opacity-50"
        />
        <button
          type="submit"
          :disabled="store.isStreaming || !inputText.trim()"
          class="inline-flex items-center gap-1.5 rounded-xl bg-gradient-to-r from-amber-600 to-amber-500 px-5 py-2.5 text-sm font-semibold text-stone-950 transition hover:from-amber-500 hover:to-amber-400 disabled:opacity-40"
        >
          <Send class="h-4 w-4" />
          行动
        </button>
      </form>
    </div>
  </section>
</template>
