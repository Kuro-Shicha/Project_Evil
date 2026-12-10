<script setup lang="ts">
import {
  ArrowLeft,
  Backpack,
  Compass,
  Dices,
  FileText,
  RotateCcw,
  Skull,
  Swords,
  Trophy,
} from 'lucide-vue-next'
import { computed } from 'vue'
import { useGameStore } from '../stores/gameStore'
import { ATTR_LABELS, type AttrKey } from '../types/game'

defineProps<{
  open: boolean
}>()

const emit = defineEmits<{
  close: []
}>()

const store = useGameStore()

const player = computed(() => store.snapshot?.player ?? null)
const worldMeta = computed(() => store.snapshot?.world_meta ?? null)
const worldState = computed(() => store.snapshot?.world ?? null)
const currentNode = computed(() => store.snapshot?.current_node ?? null)
const allNodes = computed(() => store.snapshot?.all_nodes ?? [])
const isVictory = computed(() => store.snapshot?.game_status === 'victory')

const attrKeys: AttrKey[] = [
  'strength',
  'dexterity',
  'intelligence',
  'fortune',
  'will',
  'tolerance',
]

const visitedCount = computed(() => allNodes.value.filter((n) => n.visited).length)
const resolvedCount = computed(() => allNodes.value.filter((n) => n.event_resolved).length)
const totalTurns = computed(() => store.feed.filter((i) => i.role === 'player').length)
const itemCount = computed(() => player.value?.inventory?.items.length ?? 0)

const rollStats = computed(() => {
  let total = 0
  let success = 0
  let critSuccess = 0
  let critFailure = 0
  for (const item of store.feed) {
    for (const r of item.rolls ?? []) {
      // 仅统计玩家自身掷骰（或未标注行动者的旧记录）
      if (r.actor_name && player.value && r.actor_name !== player.value.name) continue
      total += 1
      if (r.outcome === 'critical_success') {
        critSuccess += 1
        success += 1
      } else if (r.outcome === 'success' || r.outcome === 'hard_success') {
        success += 1
      } else if (r.outcome === 'critical_failure') {
        critFailure += 1
      }
    }
  }
  return { total, success, critSuccess, critFailure }
})

const finalNarrative = computed(() => {
  const lastDm = [...store.feed].reverse().find((i) => i.role === 'dm' && i.text.trim())
  return lastDm?.text ?? '你在冒险途中耗尽了最后一点生命力。'
})

async function handleRestart() {
  emit('close')
  await store.resetWorld()
}

function handleBackHome() {
  emit('close')
  store.backToHome()
}
</script>

<template>
  <Teleport to="body">
    <div
      v-if="open && player"
      class="fixed inset-0 z-50 flex items-center justify-center bg-black/85 p-4 backdrop-blur-[2px]"
    >
      <div
        class="crpg-panel-ornate max-h-[92vh] w-full max-w-2xl overflow-y-auto p-6 shadow-[0_24px_64px_-12px_rgba(0,0,0,0.95)]"
        :class="isVictory ? 'border-[#c59f60]/65' : 'border-[#c2414b]/55'"
      >
        <!-- 终局抬头（通关胜利 / 角色阵亡） -->
        <div class="flex flex-col items-center border-b border-[#e0ceb1]/12 pb-5 text-center">
          <div
            class="flex h-14 w-14 items-center justify-center border shadow-inner"
            :class="
              isVictory
                ? 'border-[#c59f60]/70 bg-[#292012] text-[#f0d399]'
                : 'border-[#c2414b]/60 bg-[#261215] text-[#e87c85]'
            "
          >
            <Trophy v-if="isVictory" class="h-7 w-7" />
            <Skull v-else class="h-7 w-7" />
          </div>
          <h2
            class="font-serif-rpg mt-3.5 text-2xl font-bold tracking-[0.18em]"
            :class="isVictory ? 'text-[#f5dfb2]' : 'text-[#f2c4c8]'"
          >
            {{ isVictory ? '冒险通关胜利' : '角色已阵亡' }}
          </h2>
          <p class="mt-1.5 text-xs text-[#9a8f80]">
            <strong class="text-[#f0e5d1]">{{ player.name }}</strong>
            {{ isVictory ? '征服了' : '倒在了' }}
            <strong class="text-[#e5c78e]">{{ currentNode?.node_name ?? '未知区域' }}</strong>
            <span v-if="worldMeta?.title"> · 《{{ worldMeta.title }}》</span>
          </p>
        </div>

        <!-- 本局核心战绩统计 -->
        <div class="mt-5 grid grid-cols-2 gap-2.5 sm:grid-cols-4">
          <div class="crpg-inset p-3">
            <div class="flex items-center gap-1.5 text-[11px] text-[#8a7f71]">
              <Compass class="h-3.5 w-3.5 text-[#c59f60]" />
              探索节点
            </div>
            <div class="font-mono-rpg mt-1 text-lg font-bold text-[#f2e5cb]">
              {{ visitedCount }}<span class="text-xs font-normal text-[#7c7265]"> / {{ allNodes.length }}</span>
            </div>
            <div class="font-mono-rpg text-[10.5px] text-[#7c7265]">
              完成事件 {{ resolvedCount }} 处
            </div>
          </div>

          <div class="crpg-inset p-3">
            <div class="flex items-center gap-1.5 text-[11px] text-[#8a7f71]">
              <Swords class="h-3.5 w-3.5 text-[#c59f60]" />
              行动回合
            </div>
            <div class="font-mono-rpg mt-1 text-lg font-bold text-[#f2e5cb]">
              {{ totalTurns }}
            </div>
            <div class="font-mono-rpg text-[10.5px] text-[#7c7265]">
              世界版本 v{{ worldState?.version ?? 0 }}
            </div>
          </div>

          <div class="crpg-inset p-3">
            <div class="flex items-center gap-1.5 text-[11px] text-[#8a7f71]">
              <Dices class="h-3.5 w-3.5 text-[#c59f60]" />
              检定记录
            </div>
            <div class="font-mono-rpg mt-1 text-lg font-bold text-[#f2e5cb]">
              {{ rollStats.success }}<span class="text-xs font-normal text-[#7c7265]"> / {{ rollStats.total }}</span>
            </div>
            <div class="font-mono-rpg text-[10.5px] text-[#7c7265]">
              大成 {{ rollStats.critSuccess }} · 大败 {{ rollStats.critFailure }}
            </div>
          </div>

          <div class="crpg-inset p-3">
            <div class="flex items-center gap-1.5 text-[11px] text-[#8a7f71]">
              <Backpack class="h-3.5 w-3.5 text-[#c59f60]" />
              携带物品
            </div>
            <div class="font-mono-rpg mt-1 text-lg font-bold text-[#f2e5cb]">
              {{ itemCount }}<span class="text-xs font-normal text-[#7c7265]"> 件</span>
            </div>
            <div class="font-mono-rpg text-[10.5px] text-[#7c7265]">
              额外骰池 {{ player.extra_dice.length }}/5
            </div>
          </div>
        </div>

        <!-- 最终属性与最后经过 -->
        <div class="mt-4 space-y-3">
          <div class="crpg-inset p-3.5">
            <div class="mb-2 flex items-center justify-between">
              <span class="text-xs font-semibold text-[#dfd6c7]">最终属性状态</span>
              <span class="font-mono-rpg text-[11px] text-[#e06c75]">
                HP 0 / {{ player.max_hp }} · MP {{ player.mp }} / {{ player.max_mp }}
              </span>
            </div>
            <div class="font-mono-rpg grid grid-cols-3 gap-1.5 text-xs sm:grid-cols-6">
              <div
                v-for="key in attrKeys"
                :key="key"
                class="border border-[#e0ceb1]/10 bg-[#12100d] px-2 py-1.5 text-center"
              >
                <div class="text-[10.5px] text-[#8a7f71]">{{ ATTR_LABELS[key] }}</div>
                <div class="mt-0.5 font-bold text-[#f0e2c6]">
                  {{ player.effective_attributes[key] }}
                </div>
              </div>
            </div>
          </div>

          <div class="border-l-2 border-[#c2414b]/75 bg-[#1b1213] px-4 py-3">
            <div class="text-[11px] font-semibold text-[#e69ca2]">最后经过</div>
            <p class="font-serif-rpg mt-1 whitespace-pre-wrap text-sm leading-relaxed text-[#dfd6c7]">
              {{ finalNarrative }}
            </p>
          </div>
        </div>

        <!-- 结算操作按钮 -->
        <div class="mt-6 flex flex-wrap items-center justify-between gap-2.5 border-t border-[#e0ceb1]/12 pt-4">
          <button
            type="button"
            class="crpg-btn-ghost inline-flex items-center gap-1.5 px-3.5 py-2 text-xs"
            @click="emit('close')"
          >
            <FileText class="h-3.5 w-3.5" />
            回顾事件记录
          </button>

          <div class="flex items-center gap-2">
            <button
              type="button"
              class="crpg-btn-ghost inline-flex items-center gap-1.5 px-4 py-2 text-xs"
              @click="handleBackHome"
            >
              <ArrowLeft class="h-3.5 w-3.5" />
              返回大厅
            </button>
            <button
              type="button"
              :disabled="store.isLoading"
              class="crpg-btn-brass inline-flex items-center gap-1.5 px-5 py-2 text-xs disabled:opacity-40"
              @click="handleRestart"
            >
              <RotateCcw class="h-3.5 w-3.5" />
              {{ store.isLoading ? '重置中...' : '重新开始本剧本' }}
            </button>
          </div>
        </div>
      </div>
    </div>
  </Teleport>
</template>
