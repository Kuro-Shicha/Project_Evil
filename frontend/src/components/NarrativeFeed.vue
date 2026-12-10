<script setup lang="ts">
import { BookOpen, Feather, Loader2, RefreshCw, RotateCcw, Send, Skull } from 'lucide-vue-next'
import { computed, nextTick, ref, watch } from 'vue'
import { useGameStore } from '../stores/gameStore'
import RollAndDiffPanel from './RollAndDiffPanel.vue'

const emit = defineEmits<{
  openSettlement: []
}>()

const store = useGameStore()
const inputText = ref('')
const scrollRef = ref<HTMLElement | null>(null)
const isDead = computed(() => store.snapshot?.player?.is_alive === false)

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
  <section class="crpg-scroll-surface flex h-full min-h-0 flex-1 flex-col overflow-hidden">
    <!-- 书卷天头眉栏 -->
    <div
      class="flex shrink-0 items-center justify-between border-b border-[#c59f60]/20 bg-[#12100d]/90 px-5 py-2.5"
    >
      <div class="flex items-center gap-2">
        <BookOpen class="h-4 w-4 text-[#c59f60]" />
        <span class="font-serif-rpg text-xs font-bold tracking-[0.14em] text-[#e8dcc6]">
          事件记录
        </span>
      </div>

      <div class="flex items-center gap-3">
        <span
          v-if="store.isStreaming"
          class="inline-flex items-center gap-1.5 text-xs text-[#e5c78e]"
        >
          <Loader2 class="h-3.5 w-3.5 animate-spin text-[#c59f60]" />
          处理中...
        </span>
        <span v-else class="font-mono-rpg text-[11px] text-[#7c7265]">
          {{ store.feed.length }} 条记录
        </span>
      </div>
    </div>

    <!-- 极乐迪斯科风纵向宽边距阅读流 -->
    <div ref="scrollRef" class="min-h-0 flex-1 overflow-y-auto px-5 py-6 md:px-9 lg:px-11">
      <div class="mx-auto max-w-[68ch] space-y-6">
        <article v-for="item in store.feed" :key="item.id">
          <!-- 系统章节分隔线 -->
          <div
            v-if="item.role === 'system'"
            class="my-2 flex items-center gap-3 py-1.5 text-center text-[11.5px] tracking-wider text-[#8d8273]"
          >
            <span class="h-px flex-1 bg-gradient-to-r from-transparent to-[#c59f60]/30" />
            <span class="font-serif-rpg shrink-0 px-1 text-[#b8aa95]">◆ {{ item.text }} ◆</span>
            <span class="h-px flex-1 bg-gradient-to-l from-transparent to-[#c59f60]/30" />
          </div>

          <!-- 玩家抉择引言（古典左竖铜线引文块） -->
          <div
            v-else-if="item.role === 'player'"
            class="border-l-2 border-[#c59f60] bg-[#1c1813]/80 px-4 py-2.5"
          >
            <div class="flex items-center justify-between text-[11px]">
              <span class="font-semibold text-[#c59f60]">你</span>
              <span class="font-mono-rpg text-[10.5px] text-[#73695d]">{{ item.timestamp }}</span>
            </div>
            <p class="font-serif-rpg mt-1 text-[15px] font-semibold tracking-wide text-[#f3e6cc]">
              {{ item.text }}
            </p>
          </div>

          <!-- DM 叙事正文 + 检定铭牌 + 状态结算 -->
          <div v-else class="space-y-2 pb-1">
            <RollAndDiffPanel
              :rolls="item.rolls"
              :state-changes="item.stateChanges"
              :rule-error="item.ruleError"
            />

            <p
              class="font-serif-rpg whitespace-pre-wrap text-[16px] leading-[1.95] tracking-[0.025em] text-[#e6dfd1]"
            >
              {{ item.text }}
              <span
                v-if="item.streaming"
                class="ml-1 inline-block h-4 w-1.5 animate-pulse bg-[#c59f60] align-middle"
              />
            </p>
          </div>
        </article>
      </div>
    </div>

    <!-- 底部：角色阵亡时展示结算入口，存活时展示参考行动与输入框 -->
    <div class="shrink-0 border-t border-[#c59f60]/22 bg-[#0f0e0b] px-5 py-3.5 md:px-8">
      <div
        v-if="isDead && !store.isStreaming"
        class="mx-auto flex max-w-[68ch] flex-wrap items-center justify-between gap-3 border border-[#c2414b]/45 bg-[#211214] px-4 py-3"
      >
        <div class="flex items-center gap-2 text-xs text-[#f2b8be]">
          <Skull class="h-4 w-4 text-[#e06c75]" />
          <span>角色已阵亡，无法继续行动。</span>
        </div>
        <div class="flex items-center gap-2">
          <button
            type="button"
            class="crpg-btn-ghost px-3.5 py-1.5 text-xs"
            @click="emit('openSettlement')"
          >
            查看结算
          </button>
          <button
            type="button"
            :disabled="store.isLoading"
            class="crpg-btn-brass inline-flex items-center gap-1.5 px-4 py-1.5 text-xs disabled:opacity-40"
            @click="store.resetWorld()"
          >
            <RotateCcw class="h-3.5 w-3.5" />
            重新开始
          </button>
        </div>
      </div>

      <div v-else class="mx-auto max-w-[68ch] space-y-3">
        <!-- 编号式对话/行动构想列表 -->
        <div>
          <div class="mb-1.5 flex items-center justify-between">
            <span class="crpg-kicker flex items-center gap-1.5">
              <Feather class="h-3 w-3 text-[#c59f60]" />
              参考行动
            </span>
            <button
              type="button"
              title="换一批"
              :disabled="store.isStreaming || store.isLoadingSuggestions"
              class="inline-flex items-center gap-1 text-[11px] text-[#8d8273] transition hover:text-[#e5c78e] disabled:opacity-40"
              @click="store.refreshSuggestions()"
            >
              <RefreshCw
                class="h-3 w-3"
                :class="store.isLoadingSuggestions ? 'animate-spin text-[#c59f60]' : ''"
              />
              换一批
            </button>
          </div>

          <div
            v-if="store.isLoadingSuggestions && store.suggestions.length === 0"
            class="py-1 text-xs text-[#73695d]"
          >
            生成中...
          </div>

          <div
            v-else-if="store.suggestions.length > 0"
            class="grid grid-cols-1 gap-1 sm:grid-cols-2"
          >
            <button
              v-for="(hint, idx) in store.suggestions"
              :key="hint"
              type="button"
              :disabled="store.isStreaming"
              class="group flex items-baseline gap-2 border border-transparent bg-[#161411]/80 px-2.5 py-1.5 text-left text-xs text-[#cfc5b4] transition hover:border-[#c59f60]/40 hover:bg-[#211c15] hover:text-[#f5e7ca] disabled:opacity-40"
              @click="useHint(hint)"
            >
              <span class="font-mono-rpg font-bold text-[#c59f60] group-hover:text-[#e5c78e]">
                {{ idx + 1 }}.
              </span>
              <span class="leading-snug">{{ hint }}</span>
            </button>
          </div>
        </div>

        <!-- 自由行动输入框 -->
        <form class="flex gap-2" @submit.prevent="handleSubmit">
          <input
            v-model="inputText"
            type="text"
            :disabled="store.isStreaming"
            placeholder="输入你的行动..."
            class="crpg-input flex-1 px-3.5 py-2.5 text-sm disabled:opacity-50"
          />
          <button
            type="submit"
            :disabled="store.isStreaming || !inputText.trim()"
            class="crpg-btn-brass inline-flex shrink-0 items-center gap-1.5 px-5 py-2.5 text-sm disabled:opacity-40"
          >
            <Send class="h-3.5 w-3.5" />
            行动
          </button>
        </form>
      </div>
    </div>
  </section>
</template>
