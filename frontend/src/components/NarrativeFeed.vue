<script setup lang="ts">
import {
  BookOpen,
  Feather,
  Loader2,
  RefreshCw,
  RotateCcw,
  Send,
  Skull,
  Trophy,
} from 'lucide-vue-next'
import { computed, nextTick, ref, watch } from 'vue'
import { useGameStore } from '../stores/gameStore'
import { EVENT_TYPE_META } from '../types/game'
import RollAndDiffPanel from './RollAndDiffPanel.vue'

const emit = defineEmits<{
  openSettlement: []
}>()

const store = useGameStore()
const inputText = ref('')
const scrollRef = ref<HTMLElement | null>(null)
const isDead = computed(
  () => store.snapshot?.player?.is_alive === false || store.snapshot?.game_status === 'defeat',
)
const isVictory = computed(() => store.snapshot?.game_status === 'victory')
const isEnded = computed(() => isDead.value || isVictory.value)
const currentNode = computed(() => store.snapshot?.current_node ?? null)
const activeEvent = computed(() => currentNode.value?.active_event ?? null)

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
  if (!val || store.isStreaming || isEnded.value) return
  inputText.value = ''
  await store.sendAction(val)
}

function useHint(hint: string) {
  if (store.isStreaming || isEnded.value) return
  inputText.value = hint
  handleSubmit()
}
</script>

<template>
  <!-- 右侧贴边全高《极乐迪斯科》式对话与叙事长栏 -->
  <section class="flex h-full min-h-0 flex-col bg-[#14120f]">
    <!-- 顶部栏 + 固定当前节点随机事件横幅 -->
    <div class="shrink-0 border-b border-[#e2ceae]/12 bg-[#100e0c]">
      <div class="flex items-center justify-between px-4 py-2">
        <div class="flex items-center gap-2">
          <BookOpen class="h-3.5 w-3.5 text-[#c8a05a]" />
          <span class="font-serif-rpg text-xs font-bold tracking-[0.12em] text-[#e8dcc6]">
            事件记录
          </span>
        </div>

        <span
          v-if="store.isStreaming"
          class="inline-flex items-center gap-1.5 text-[11px] text-[#ebcd91]"
        >
          <Loader2 class="h-3 w-3 animate-spin text-[#c8a05a]" />
          处理中...
        </span>
        <span v-else class="font-mono-rpg text-[10.5px] text-[#7c7265]">
          {{ store.feed.length }} 条记录
        </span>
      </div>

      <!-- 常驻当前节点随机事件提示栏 -->
      <div
        v-if="activeEvent && currentNode"
        class="border-t border-[#e2ceae]/10 bg-[#181511] px-4 py-2"
      >
        <div class="flex items-center justify-between gap-2">
          <div class="flex min-w-0 items-center gap-1.5">
            <span
              class="shrink-0 border px-1.5 py-0.5 text-[10px] font-semibold"
              :class="
                currentNode.event_resolved
                  ? 'border-[#e2ceae]/14 bg-[#12100d] text-[#7c7265]'
                  : EVENT_TYPE_META[activeEvent.event_type].badgeClass
              "
            >
              {{ EVENT_TYPE_META[activeEvent.event_type].label }}
            </span>
            <span class="font-serif-rpg truncate text-xs font-bold text-[#f0e5d1]">
              {{ activeEvent.title }}
            </span>
          </div>
          <span
            class="shrink-0 text-[10.5px] font-medium"
            :class="currentNode.event_resolved ? 'text-[#76c89f]' : 'text-[#ebcd91]'"
          >
            {{ currentNode.event_resolved ? '已结束 · 可离开' : '进行中' }}
          </span>
        </div>
        <p class="mt-1 line-clamp-2 text-[11.5px] leading-relaxed text-[#a89d8e]">
          {{ activeEvent.description }}
        </p>
      </div>
    </div>

    <!-- 中部高对比度纵向叙事对话流 -->
    <div ref="scrollRef" class="min-h-0 flex-1 overflow-y-auto px-5 py-5">
      <div class="space-y-5">
        <article v-for="item in store.feed" :key="item.id">
          <!-- 系统章节分隔线 -->
          <div
            v-if="item.role === 'system'"
            class="flex items-center gap-2.5 py-1 text-center text-[11px] text-[#8d8273]"
          >
            <span class="h-px flex-1 bg-gradient-to-r from-transparent to-[#c8a05a]/30" />
            <span class="font-serif-rpg shrink-0 text-[#b8aa95]">◆ {{ item.text }} ◆</span>
            <span class="h-px flex-1 bg-gradient-to-l from-transparent to-[#c8a05a]/30" />
          </div>

          <!-- 玩家抉择块 -->
          <div
            v-else-if="item.role === 'player'"
            class="border-l-2 border-[#c8a05a] bg-[#1e1913] px-3.5 py-2"
          >
            <div class="flex items-center justify-between text-[10.5px]">
              <span class="font-semibold text-[#c8a05a]">你</span>
              <span class="font-mono-rpg text-[#73695d]">{{ item.timestamp }}</span>
            </div>
            <p class="font-serif-rpg mt-0.5 text-[14.5px] font-semibold text-[#f3e6cc]">
              {{ item.text }}
            </p>
          </div>

          <!-- DM 叙事正文 + 检定铭牌 + 状态结算 + 失败区分 + RAG/追踪抽屉 -->
          <div v-else class="space-y-1.5">
            <!-- 明确区分“模型调用失败 / 规划降级”与“角色主动等待” -->
            <div
              v-if="item.fallbackReason === 'model_error'"
              class="border border-[#c2414b]/55 bg-[#261114] px-2.5 py-1 text-[11px] text-[#f3b6bc]"
            >
              模型调用失败（未执行角色动作，非角色主动等待）
            </div>
            <div
              v-else-if="item.fallbackReason === 'validation_fallback'"
              class="border border-[#c8a05a]/50 bg-[#251d11] px-2.5 py-1 text-[11px] text-[#f2dba6]"
            >
              规划输出校验失败，已自动降级为安全等待（非角色主动选择）
            </div>

            <RollAndDiffPanel
              :rolls="item.rolls"
              :state-changes="item.stateChanges"
              :rule-error="item.ruleError"
            />

            <p
              class="font-serif-rpg whitespace-pre-wrap text-[15px] leading-[1.88] tracking-[0.015em] text-[#e6dfd1]"
            >
              {{ item.text }}
              <span
                v-if="item.streaming"
                class="ml-1 inline-block h-4 w-1.5 animate-pulse bg-[#c8a05a] align-middle"
              />
            </p>

            <!-- 多步决策玩家确认点（高危续步暂停确认） -->
            <div
              v-if="item.pendingConfirmation && !item.streaming"
              class="mt-1.5 border border-[#c8a05a]/55 bg-[#1e1810] p-2.5 text-xs text-[#f2e2be]"
            >
              <p class="leading-relaxed">{{ item.pendingConfirmation.prompt }}</p>
              <div class="mt-2 flex items-center gap-2">
                <button
                  type="button"
                  :disabled="store.isStreaming || isEnded"
                  class="crpg-btn-brass px-3 py-1 text-[11px] disabled:opacity-40"
                  @click="
                    () => {
                      const nextCmd = item.pendingConfirmation?.suggested_input
                      item.pendingConfirmation = null
                      if (nextCmd) useHint(nextCmd)
                    }
                  "
                >
                  确认继续：{{ item.pendingConfirmation.suggested_input }}
                </button>
                <button
                  type="button"
                  class="crpg-btn-ghost px-2.5 py-1 text-[11px]"
                  @click="item.pendingConfirmation = null"
                >
                  暂不继续
                </button>
              </div>
            </div>

            <!-- 可折叠 Agent 运行追踪 & RAG 召回来源面板 -->
            <details
              v-if="item.agentTrace && !item.streaming"
              class="mt-1 border border-[#e2ceae]/12 bg-[#100e0c] px-2.5 py-1.5 text-[11px] text-[#988e7f]"
            >
              <summary class="cursor-pointer select-none text-[10.5px] text-[#8d8273] hover:text-[#d9cbb5]">
                Agent 追踪 · {{ item.agentTrace.step_count }}/{{ item.agentTrace.max_steps }}步 ·
                {{ item.agentTrace.total_ms }}ms
                <span v-if="item.agentTrace.retry_count > 0" class="text-[#e7ca94]">
                  · 重试 {{ item.agentTrace.retry_count }} 次
                </span>
                <span v-if="(item.agentTrace.rag_hits?.length ?? 0) > 0" class="text-[#8cbde6]">
                  · RAG 召回 {{ item.agentTrace.rag_hits.length }} 条
                </span>
              </summary>

              <div class="mt-2 space-y-2 border-t border-[#e2ceae]/10 pt-2 text-[10.5px]">
                <div class="font-mono-rpg flex flex-wrap gap-x-3 gap-y-1 text-[#857b6e]">
                  <span>状态: {{ item.agentTrace.status }}</span>
                  <span>RAG: {{ item.agentTrace.timings_ms?.rag_ms ?? 0 }}ms</span>
                  <span>规划: {{ item.agentTrace.timings_ms?.plan_ms ?? 0 }}ms</span>
                  <span>执行: {{ item.agentTrace.timings_ms?.execute_ms ?? 0 }}ms</span>
                  <span>叙事: {{ item.agentTrace.timings_ms?.narrate_ms ?? 0 }}ms</span>
                </div>

                <div v-if="item.agentTrace.steps?.length" class="space-y-1">
                  <div class="font-medium text-[#b8aa95]">执行步骤：</div>
                  <div
                    v-for="st in item.agentTrace.steps"
                    :key="st.step_index"
                    class="flex items-center justify-between gap-2 bg-[#161411] px-2 py-1"
                  >
                    <span class="truncate text-[#d2c8b8]">
                      #{{ st.step_index }} [{{ String(st.action?.type ?? '') }}] {{ st.summary }}
                    </span>
                    <span class="font-mono-rpg shrink-0 text-[10px] text-[#7c7265]">
                      {{ st.duration_ms }}ms
                    </span>
                  </div>
                </div>

                <div v-if="item.agentTrace.rag_hits?.length" class="space-y-1">
                  <div class="font-medium text-[#9ec7ec]">RAG 召回内容与来源：</div>
                  <div
                    v-for="hit in item.agentTrace.rag_hits"
                    :key="hit.doc_id"
                    class="border-l-2 border-[#4d82b3]/60 bg-[#121820] px-2 py-1"
                  >
                    <div class="flex items-center justify-between gap-2 text-[10px] text-[#8cbde6]">
                      <span>{{ hit.source_label }}</span>
                      <span class="font-mono-rpg">score {{ hit.score }}</span>
                    </div>
                    <p class="mt-0.5 line-clamp-2 text-[#c4ccd6]">{{ hit.content }}</p>
                  </div>
                </div>
              </div>
            </details>
          </div>
        </article>
      </div>
    </div>

    <!-- 底部：终局横幅（阵亡/通关）或 极乐迪斯科式编号行动选项 + 输入框 -->
    <div class="shrink-0 border-t border-[#c8a05a]/25 bg-[#0e0d0b] px-4 py-3">
      <div
        v-if="isEnded && !store.isStreaming"
        class="flex flex-wrap items-center justify-between gap-2.5 border px-3.5 py-2.5"
        :class="
          isVictory
            ? 'border-[#c59f60]/55 bg-[#221b11]'
            : 'border-[#c2414b]/45 bg-[#211214]'
        "
      >
        <div
          class="flex items-center gap-2 text-xs"
          :class="isVictory ? 'text-[#f5dfb2]' : 'text-[#f2b8be]'"
        >
          <Trophy v-if="isVictory" class="h-4 w-4 text-[#e5c78e]" />
          <Skull v-else class="h-4 w-4 text-[#e06c75]" />
          <span>{{
            isVictory ? '恭喜通关！你已击败首领并完成本局目标。' : '角色已阵亡，无法继续行动。'
          }}</span>
        </div>
        <div class="flex items-center gap-2">
          <button
            type="button"
            class="crpg-btn-ghost px-3 py-1.5 text-xs"
            @click="emit('openSettlement')"
          >
            查看结算
          </button>
          <button
            type="button"
            :disabled="store.isLoading"
            class="crpg-btn-brass inline-flex items-center gap-1.5 px-3.5 py-1.5 text-xs disabled:opacity-40"
            @click="store.resetWorld()"
          >
            <RotateCcw class="h-3.5 w-3.5" />
            重新开始
          </button>
        </div>
      </div>

      <div v-else class="space-y-2.5">
        <!-- 编号式对话/行动选项 -->
        <div>
          <div class="mb-1 flex items-center justify-between">
            <span class="crpg-kicker flex items-center gap-1">
              <Feather class="h-3 w-3 text-[#c8a05a]" />
              参考行动
            </span>
            <button
              type="button"
              title="换一批"
              :disabled="store.isStreaming || store.isLoadingSuggestions"
              class="inline-flex items-center gap-1 text-[11px] text-[#8d8273] transition hover:text-[#ebcd91] disabled:opacity-40"
              @click="store.refreshSuggestions()"
            >
              <RefreshCw
                class="h-3 w-3"
                :class="store.isLoadingSuggestions ? 'animate-spin text-[#c8a05a]' : ''"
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

          <div v-else-if="store.suggestions.length > 0" class="space-y-1">
            <button
              v-for="(hint, idx) in store.suggestions"
              :key="hint"
              type="button"
              :disabled="store.isStreaming"
              class="group flex w-full items-baseline gap-2 border border-transparent bg-[#161411] px-2.5 py-1.5 text-left text-xs text-[#d2c8b8] transition hover:border-[#c8a05a]/45 hover:bg-[#221c14] hover:text-[#f5e7ca] disabled:opacity-40"
              @click="useHint(hint)"
            >
              <span class="font-mono-rpg font-bold text-[#c8a05a] group-hover:text-[#ebcd91]">
                {{ idx + 1 }}.
              </span>
              <span class="leading-snug">{{ hint }}</span>
            </button>
          </div>
        </div>

        <!-- 自由输入指令栏 -->
        <form class="flex gap-2" @submit.prevent="handleSubmit">
          <input
            v-model="inputText"
            type="text"
            :disabled="store.isStreaming"
            placeholder="输入你的行动..."
            class="crpg-input flex-1 px-3 py-2 text-sm disabled:opacity-50"
          />
          <button
            type="submit"
            :disabled="store.isStreaming || !inputText.trim()"
            class="crpg-btn-brass inline-flex shrink-0 items-center gap-1.5 px-4 py-2 text-xs disabled:opacity-40"
          >
            <Send class="h-3.5 w-3.5" />
            行动
          </button>
        </form>
      </div>
    </div>
  </section>
</template>
