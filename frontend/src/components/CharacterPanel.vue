<script setup lang="ts">
import {
  Dices,
  Flame,
  Heart,
  RotateCcw,
  ShieldAlert,
  Sparkles,
  User,
} from 'lucide-vue-next'
import { computed } from 'vue'
import { useGameStore } from '../stores/gameStore'
import { ATTR_LABELS, type AttrKey } from '../types/game'
import TarkovInventory from './TarkovInventory.vue'

const store = useGameStore()
const player = computed(() => store.snapshot?.player ?? null)
const world = computed(() => store.snapshot?.world ?? null)

const attrKeys: AttrKey[] = [
  'strength',
  'dexterity',
  'intelligence',
  'fortune',
  'will',
  'tolerance',
]

const hpPercent = computed(() => {
  if (!player.value || player.value.max_hp <= 0) return 0
  return Math.max(0, Math.min(100, (player.value.hp / player.value.max_hp) * 100))
})

const mpPercent = computed(() => {
  if (!player.value || player.value.max_mp <= 0) return 0
  return Math.max(0, Math.min(100, (player.value.mp / player.value.max_mp) * 100))
})

function attrDelta(key: AttrKey): number {
  if (!player.value) return 0
  return player.value.effective_attributes[key] - player.value.attributes[key]
}
</script>

<template>
  <aside
    class="flex h-full flex-col gap-4 rounded-2xl border border-stone-800/90 bg-stone-950/80 p-4 backdrop-blur-md"
  >
    <!-- 角色抬头 -->
    <div class="flex items-center justify-between border-b border-stone-800/80 pb-3">
      <div class="flex items-center gap-2.5">
        <div
          class="flex h-10 w-10 items-center justify-center rounded-xl border border-amber-500/40 bg-amber-500/10 text-amber-300"
        >
          <User class="h-5 w-5" />
        </div>
        <div>
          <h2 class="font-serif-rpg text-base font-semibold tracking-wide text-stone-100">
            {{ player?.name ?? '加载中...' }}
          </h2>
          <p class="text-xs text-stone-400">
            状态：
            <span :class="player?.is_alive ? 'text-emerald-400' : 'text-rose-400'">
              {{ player?.is_alive ? '存活' : '已阵亡' }}
            </span>
            <span v-if="world" class="ml-2 text-stone-500">v{{ world.version }}</span>
          </p>
        </div>
      </div>

      <button
        type="button"
        :disabled="store.isStreaming || store.isLoading"
        title="重置世界"
        class="flex items-center gap-1 rounded-lg border border-stone-700/80 bg-stone-900 px-2.5 py-1.5 text-xs text-stone-300 transition hover:border-amber-500/50 hover:text-amber-200 disabled:opacity-40"
        @click="store.resetWorld()"
      >
        <RotateCcw class="h-3.5 w-3.5" />
        重置
      </button>
    </div>

    <!-- HP / MP 血蓝条 -->
    <div v-if="player" class="space-y-3">
      <div>
        <div class="mb-1 flex items-center justify-between text-xs">
          <span class="flex items-center gap-1 font-medium text-rose-300">
            <Heart class="h-3.5 w-3.5 fill-rose-500/40 text-rose-400" />
            生命值 HP
          </span>
          <span class="font-mono text-stone-200">{{ player.hp }} / {{ player.max_hp }}</span>
        </div>
        <div class="h-2.5 w-full overflow-hidden rounded-full bg-stone-900 ring-1 ring-stone-800">
          <div
            class="h-full rounded-full bg-gradient-to-r from-rose-700 via-rose-500 to-red-400 transition-all duration-500"
            :style="{ width: `${hpPercent}%` }"
          />
        </div>
      </div>

      <div>
        <div class="mb-1 flex items-center justify-between text-xs">
          <span class="flex items-center gap-1 font-medium text-sky-300">
            <Sparkles class="h-3.5 w-3.5 text-sky-400" />
            魔力值 MP
          </span>
          <span class="font-mono text-stone-200">{{ player.mp }} / {{ player.max_mp }}</span>
        </div>
        <div class="h-2 w-full overflow-hidden rounded-full bg-stone-900 ring-1 ring-stone-800">
          <div
            class="h-full rounded-full bg-gradient-to-r from-blue-700 via-sky-500 to-cyan-400 transition-all duration-500"
            :style="{ width: `${mpPercent}%` }"
          />
        </div>
      </div>
    </div>

    <!-- 六维属性（基础锁定 vs 当前有效） -->
    <div v-if="player" class="space-y-2">
      <div class="flex items-center justify-between">
        <span class="text-xs font-semibold uppercase tracking-wider text-stone-400">
          六维属性（有效 / 基础）
        </span>
        <span class="text-[11px] text-stone-500">1d100 检定阈值</span>
      </div>
      <div class="grid grid-cols-2 gap-2">
        <div
          v-for="key in attrKeys"
          :key="key"
          class="rounded-xl border border-stone-800/80 bg-stone-900/70 px-3 py-2"
        >
          <div class="flex items-center justify-between">
            <span class="text-xs text-stone-400">{{ ATTR_LABELS[key] }}</span>
            <span
              v-if="attrDelta(key) !== 0"
              class="rounded px-1 text-[10px] font-mono font-semibold"
              :class="
                attrDelta(key) < 0
                  ? 'bg-rose-500/20 text-rose-300'
                  : 'bg-emerald-500/20 text-emerald-300'
              "
            >
              {{ attrDelta(key) > 0 ? `+${attrDelta(key)}` : attrDelta(key) }}
            </span>
          </div>
          <div class="mt-1 flex items-baseline gap-1.5 font-mono">
            <span
              class="text-lg font-bold"
              :class="
                attrDelta(key) < 0
                  ? 'text-rose-300'
                  : attrDelta(key) > 0
                    ? 'text-emerald-300'
                    : 'text-amber-100'
              "
            >
              {{ player.effective_attributes[key] }}
            </span>
            <span class="text-[11px] text-stone-500">/ {{ player.attributes[key] }}</span>
          </div>
        </div>
      </div>
    </div>

    <!-- 额外骰池（5 槽位） -->
    <div v-if="player" class="space-y-2">
      <div class="flex items-center justify-between">
        <span class="flex items-center gap-1.5 text-xs font-semibold text-stone-300">
          <Dices class="h-3.5 w-3.5 text-amber-400" />
          额外骰池 ({{ player.extra_dice.length }}/5)
        </span>
        <span v-if="world" class="text-[11px] text-stone-500">
          行动计数: {{ world.action_count }} (每5次触发运气)
        </span>
      </div>
      <div class="grid grid-cols-5 gap-1.5">
        <div
          v-for="idx in 5"
          :key="idx"
          class="flex h-11 flex-col items-center justify-center rounded-xl border font-mono text-xs transition"
          :class="
            player.extra_dice[idx - 1]
              ? 'border-amber-500/50 bg-amber-500/15 text-amber-200 shadow-[0_0_12px_-4px_rgba(245,158,11,0.5)]'
              : 'border-dashed border-stone-800 bg-stone-900/40 text-stone-600'
          "
        >
          <span v-if="player.extra_dice[idx - 1]" class="font-bold">
            d{{ player.extra_dice[idx - 1] }}
          </span>
          <span v-else class="text-[10px]">空</span>
        </div>
      </div>
    </div>

    <!-- 塔科夫式战术物品栏（常驻整理与删除） -->
    <div v-if="player?.inventory" class="border-t border-stone-800/80 pt-3">
      <TarkovInventory :cell-size="42" :compact="true" />
    </div>

    <!-- 异常状态 -->
    <div v-if="player" class="mt-auto space-y-2 border-t border-stone-800/80 pt-3">
      <span class="flex items-center gap-1.5 text-xs font-semibold text-stone-400">
        <ShieldAlert class="h-3.5 w-3.5 text-amber-400/80" />
        当前异常状态
      </span>
      <div v-if="player.status_effects.length === 0" class="text-xs text-stone-500">
        无
      </div>
      <div v-else class="flex flex-wrap gap-1.5">
        <div
          v-for="(ef, idx) in player.status_effects"
          :key="`${ef.name}-${idx}`"
          class="flex items-center gap-1 rounded-lg border border-rose-500/40 bg-rose-500/15 px-2 py-1 text-xs text-rose-200"
        >
          <Flame class="h-3 w-3 text-rose-400" />
          <span>{{ ef.name }}</span>
          <span class="text-[10px] text-rose-300/80">
            ({{ Object.entries(ef.modifier).map(([k, v]) => `${ATTR_LABELS[k] ?? k}${v}`).join(' ') }})
          </span>
        </div>
      </div>
    </div>
  </aside>
</template>
