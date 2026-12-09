<script setup lang="ts">
import { ArrowRight, Dices, Sparkles, TrendingDown, TrendingUp } from 'lucide-vue-next'
import {
  ATTR_LABELS,
  COMBO_LABELS,
  OUTCOME_META,
  type RollDetail,
  type StateChange,
} from '../types/game'

defineProps<{
  rolls?: RollDetail[]
  stateChanges?: StateChange[]
  ruleError?: string
}>()

function formatFieldLabel(change: StateChange): string {
  if (change.field === 'hp') return 'HP'
  if (change.field === 'mp') return 'MP'
  if (change.field === 'is_alive') return '存活状态'
  if (change.field === 'extra_dice') return '额外骰池'
  if (change.field === 'status_effects') return '异常状态'
  if (change.field === 'current_node') return '所在位置'
  return ATTR_LABELS[change.field] ?? change.field
}

function formatValue(val: unknown): string {
  if (Array.isArray(val)) {
    return val.length === 0 ? '无' : val.join(', ')
  }
  if (typeof val === 'boolean') return val ? '存活' : '死亡'
  return String(val ?? '-')
}
</script>

<template>
  <div
    v-if="ruleError || (rolls && rolls.length > 0) || (stateChanges && stateChanges.length > 0)"
    class="mb-3 space-y-2.5"
  >
    <!-- 规则拦截提示 -->
    <div
      v-if="ruleError"
      class="rounded-xl border border-amber-500/40 bg-amber-500/10 px-3 py-2 text-xs text-amber-200"
    >
      ⚠️ 规则引擎拦截：{{ ruleError }}
    </div>

    <!-- 🎲 掷骰判定过程与结果卡片 -->
    <div
      v-for="(roll, idx) in rolls"
      :key="idx"
      class="animate-dice-pop rounded-xl border bg-stone-900/90 p-3 text-xs"
      :class="OUTCOME_META[roll.outcome]?.glowClass ?? 'border-stone-700'"
    >
      <div class="flex flex-wrap items-center justify-between gap-2">
        <div class="flex items-center gap-2">
          <Dices class="h-4 w-4 text-amber-400" />
          <span class="font-semibold text-stone-100">
            {{ ATTR_LABELS[roll.attr_name] ?? roll.attr_name }} 判定
          </span>
          <span class="font-mono text-stone-400">
            (阈值 ≤ {{ roll.attr_value }})
          </span>
        </div>

        <span
          class="rounded-full border px-2.5 py-0.5 text-[11px] font-bold tracking-wide"
          :class="OUTCOME_META[roll.outcome]?.badgeClass"
        >
          {{ OUTCOME_META[roll.outcome]?.label ?? roll.outcome }}
        </span>
      </div>

      <!-- 过程拆解 -->
      <div class="mt-2.5 flex flex-wrap items-center gap-2 font-mono text-[11px]">
        <!-- 1d100 原骰 -->
        <span
          class="rounded-lg border px-2 py-1"
          :class="
            roll.base_roll >= 99
              ? 'border-rose-500/60 bg-rose-500/20 text-rose-200'
              : roll.base_roll <= 5
                ? 'border-amber-400/60 bg-amber-400/20 text-amber-200'
                : 'border-stone-700 bg-stone-950 text-stone-200'
          "
        >
          1d100 = <strong>{{ roll.base_roll }}</strong>
          <span v-if="roll.base_roll >= 99" class="ml-1 text-[10px]">(强制大失败)</span>
          <span v-else-if="roll.base_roll <= 5" class="ml-1 text-[10px]">(天然大成功)</span>
        </span>

        <!-- 难度修正 -->
        <span
          v-if="roll.difficulty !== 0"
          class="rounded-lg border border-stone-700/80 bg-stone-950 px-2 py-1 text-stone-300"
        >
          难度 {{ roll.difficulty > 0 ? `+${roll.difficulty}` : roll.difficulty }}
        </span>

        <!-- 额外骰子 -->
        <span
          v-if="roll.extra_rolls.length > 0"
          class="rounded-lg border border-amber-500/40 bg-amber-500/10 px-2 py-1 text-amber-200"
        >
          额外骰 -({{ roll.extra_rolls.join('+') }})
        </span>

        <!-- 特殊组合 -->
        <span
          v-for="(combo, cIdx) in roll.combos"
          :key="cIdx"
          class="inline-flex items-center gap-1 rounded-lg border border-purple-400/50 bg-purple-500/20 px-2 py-1 text-purple-200"
        >
          <Sparkles class="h-3 w-3" />
          {{ COMBO_LABELS[combo.name] ?? combo.name }} -{{ combo.bonus }}
        </span>

        <ArrowRight class="h-3.5 w-3.5 text-stone-500" />

        <!-- 最终点数 -->
        <span class="rounded-lg border border-stone-600 bg-stone-800 px-2.5 py-1 text-stone-100">
          最终点数 <strong>{{ roll.final_value }}</strong>
          <span class="text-stone-400"> vs {{ roll.attr_value }}</span>
        </span>
      </div>
    </div>

    <!-- 📊 属性 / 血量 / 状态变化浮标 -->
    <div v-if="stateChanges && stateChanges.length > 0" class="flex flex-wrap gap-1.5">
      <div
        v-for="(ch, idx) in stateChanges"
        :key="idx"
        class="inline-flex items-center gap-1.5 rounded-lg border px-2.5 py-1 text-xs font-mono"
        :class="
          typeof ch.delta === 'number'
            ? ch.delta < 0
              ? 'border-rose-500/40 bg-rose-500/15 text-rose-200'
              : 'border-emerald-500/40 bg-emerald-500/15 text-emerald-200'
            : 'border-sky-500/35 bg-sky-500/10 text-sky-200'
        "
      >
        <TrendingDown v-if="typeof ch.delta === 'number' && ch.delta < 0" class="h-3.5 w-3.5" />
        <TrendingUp v-else-if="typeof ch.delta === 'number' && ch.delta > 0" class="h-3.5 w-3.5" />

        <span v-if="ch.entity_name" class="font-sans text-stone-300">{{ ch.entity_name }}</span>
        <span class="font-sans font-semibold">{{ formatFieldLabel(ch) }}</span>
        <span>{{ formatValue(ch.before) }} → {{ formatValue(ch.after) }}</span>
        <span v-if="typeof ch.delta === 'number'" class="font-bold">
          ({{ ch.delta > 0 ? `+${ch.delta}` : ch.delta }})
        </span>
      </div>
    </div>
  </div>
</template>
