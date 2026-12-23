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
import { ATTR_LABELS } from '../types/game'
import { ATTR_KEYS as attrKeys } from '../utils/gameFormat'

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
const isVictory = computed(() => store.isVictory)
const finalEnding = computed(() => store.snapshot?.scenario?.final_ending ?? null)
const keyChoices = computed(() => store.snapshot?.scenario?.key_choices ?? [])

const visitedCount = computed(() => allNodes.value.filter((n) => n.visited).length)
const resolvedCount = computed(() => allNodes.value.filter((n) => n.event_resolved).length)
const totalTurns = computed(
  () => store.feed.filter((i) => i.role === 'player' || i.role === 'combat').length,
)
const itemCount = computed(() => player.value?.inventory?.items.length ?? 0)

const rollStats = computed(() => {
  let total = 0
  let success = 0
  let critSuccess = 0
  let critFailure = 0
  const playerName = player.value?.name
  for (const item of store.feed) {
    for (const r of item.rolls ?? []) {
      // 统计玩家自身及其技能/事件/额外骰检定（兼容 "Name" 与 "Name(技能/方案)"）
      if (
        r.actor_name &&
        playerName &&
        r.actor_name !== playerName &&
        !r.actor_name.startsWith(`${playerName}(`)
      ) {
        continue
      }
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
  const lastEntry = [...store.feed]
    .reverse()
    .find((i) => (i.role === 'dm' || i.role === 'combat') && i.text.trim())
  return lastEntry?.text ?? '你在冒险途中耗尽了最后一点生命力。'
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
      class="fixed inset-0 z-50 flex items-center justify-center bg-[#1a1c2c]/80 p-4"
    >
      <div
        class="max-h-[92vh] w-full max-w-2xl overflow-y-auto border-4 border-[#1a1c2c] bg-white p-6 shadow-[8px_8px_0_#1a1c2c]"
      >
        <!-- 终局抬头 -->
        <div class="flex flex-col items-center border-b-2 border-[#1a1c2c] pb-5 text-center">
          <div
            class="flex h-16 w-16 items-center justify-center border-4 border-[#1a1c2c] shadow-[4px_4px_0_#1a1c2c]"
            :class="isVictory ? 'bg-[#ffec27]' : 'bg-[#ff004d]'"
          >
            <Trophy v-if="isVictory" class="h-8 w-8 text-[#1a1c2c]" />
            <Skull v-else class="h-8 w-8 text-white" />
          </div>
          <h2 class="font-serif-rpg mt-4 text-2xl font-bold tracking-[0.14em] text-[#1a1c2c]">
            {{ isVictory ? (finalEnding?.label || '冒险通关') : '角色已阵亡' }}
          </h2>
          <p v-if="isVictory && finalEnding?.description" class="mt-2 max-w-md text-xs leading-relaxed text-[#1a1c2c]/80">
            {{ finalEnding.description }}
          </p>
          <p class="mt-1.5 text-xs text-[#1a1c2c]/60">
            <strong class="text-[#1a1c2c]">{{ player.name }}</strong>
            {{ isVictory ? '征服了' : '倒在了' }}
            <strong class="text-[#ff004d]">{{ currentNode?.node_name ?? '未知区域' }}</strong>
            <span v-if="worldMeta?.title"> · 《{{ worldMeta.title }}》</span>
          </p>
        </div>

        <!-- 本局统计 -->
        <div class="grid grid-cols-2 divide-y-2 divide-[#1a1c2c]/20 border-b-2 border-[#1a1c2c] py-4 sm:grid-cols-4 sm:divide-x-2 sm:divide-y-0">
          <div class="px-3 py-1">
            <div class="flex items-center gap-1.5 text-[11px] text-[#1a1c2c]/60">
              <Compass class="h-3.5 w-3.5 text-[#ff004d]" />
              探索节点
            </div>
            <div class="font-mono-rpg mt-1 text-lg font-bold text-[#1a1c2c]">
              {{ visitedCount }}<span class="text-xs font-normal text-[#1a1c2c]/45"> / {{ allNodes.length }}</span>
            </div>
            <div class="font-mono-rpg text-[10.5px] text-[#1a1c2c]/45">
              完成事件 {{ resolvedCount }} 处
            </div>
          </div>

          <div class="px-3 py-1">
            <div class="flex items-center gap-1.5 text-[11px] text-[#1a1c2c]/60">
              <Swords class="h-3.5 w-3.5 text-[#ff004d]" />
              行动回合
            </div>
            <div class="font-mono-rpg mt-1 text-lg font-bold text-[#1a1c2c]">
              {{ totalTurns }}
            </div>
            <div class="font-mono-rpg text-[10.5px] text-[#1a1c2c]/45">
              版本 v{{ worldState?.version ?? 0 }}
            </div>
          </div>

          <div class="px-3 py-1">
            <div class="flex items-center gap-1.5 text-[11px] text-[#1a1c2c]/60">
              <Dices class="h-3.5 w-3.5 text-[#ff004d]" />
              检定记录
            </div>
            <div class="font-mono-rpg mt-1 text-lg font-bold text-[#1a1c2c]">
              {{ rollStats.success }}<span class="text-xs font-normal text-[#1a1c2c]/45"> / {{ rollStats.total }}</span>
            </div>
            <div class="font-mono-rpg text-[10.5px] text-[#1a1c2c]/45">
              大成 {{ rollStats.critSuccess }} · 大败 {{ rollStats.critFailure }}
            </div>
          </div>

          <div class="px-3 py-1">
            <div class="flex items-center gap-1.5 text-[11px] text-[#1a1c2c]/60">
              <Backpack class="h-3.5 w-3.5 text-[#ff004d]" />
              携带物品
            </div>
            <div class="font-mono-rpg mt-1 text-lg font-bold text-[#1a1c2c]">
              {{ itemCount }}<span class="text-xs font-normal text-[#1a1c2c]/45"> 件</span>
            </div>
            <div class="font-mono-rpg text-[10.5px] text-[#1a1c2c]/45">
              额外骰 {{ player.extra_dice.length }}/5
            </div>
          </div>
        </div>

        <!-- 最终属性与最后经过 -->
        <div class="space-y-4 py-4">
          <div>
            <div class="mb-2 flex items-center justify-between text-xs">
              <span class="font-semibold text-[#1a1c2c]">最终属性</span>
              <span class="font-mono-rpg text-[11px] text-[#1a1c2c]/60">
                HP {{ player.hp }}/{{ player.max_hp }} · MP {{ player.mp }}/{{ player.max_mp }}
              </span>
            </div>
            <div class="font-mono-rpg grid grid-cols-3 gap-x-4 gap-y-2 text-xs sm:grid-cols-6">
              <div
                v-for="key in attrKeys"
                :key="key"
                class="flex items-baseline justify-between border-b-2 border-[#1a1c2c]/20 pb-1 sm:flex-col sm:items-start"
              >
                <span class="text-[10.5px] text-[#1a1c2c]/60">{{ ATTR_LABELS[key] }}</span>
                <span class="font-bold text-[#1a1c2c]">
                  {{ player.effective_attributes[key] }}
                </span>
              </div>
            </div>
          </div>

          <div
            v-if="keyChoices.length > 0"
            class="border-2 border-[#1a1c2c] bg-[#f4f4f0] p-3"
          >
            <div class="mb-1.5 text-[11px] font-bold text-[#1a1c2c]">关键抉择</div>
            <div class="space-y-1 text-xs text-[#1a1c2c]/80">
              <div v-for="kc in keyChoices" :key="kc.event_id">
                <span class="font-bold text-[#1a1c2c]">{{ kc.event_title }}：</span>{{ kc.choice_label }}
              </div>
            </div>
          </div>

          <div
            class="border-l-4 pl-4 py-1"
            :class="isVictory ? 'border-[#00e436]' : 'border-[#ff004d]'"
          >
            <div class="text-[11px] font-semibold text-[#1a1c2c]/60">最后经过</div>
            <p class="font-serif-rpg mt-1 whitespace-pre-wrap text-sm leading-relaxed text-[#1a1c2c]">
              {{ finalNarrative }}
            </p>
          </div>
        </div>

        <!-- 操作按钮 -->
        <div class="flex flex-wrap items-center justify-between gap-3 border-t-2 border-[#1a1c2c] pt-4">
          <button
            type="button"
            class="crpg-btn-ghost inline-flex items-center gap-1.5 px-3.5 py-2 text-xs"
            @click="emit('close')"
          >
            <FileText class="h-3.5 w-3.5" />
            回顾记录
          </button>

          <div class="flex items-center gap-3">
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
              {{ store.isLoading ? '重置中...' : '重新开始' }}
            </button>
          </div>
        </div>
      </div>
    </div>
  </Teleport>
</template>