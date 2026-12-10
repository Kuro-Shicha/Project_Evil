<script setup lang="ts">
import { AlertCircle, ArrowRight, Dices, Sparkles, TrendingDown, TrendingUp } from 'lucide-vue-next'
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
  if (change.field === 'is_alive') return '状态'
  if (change.field === 'extra_dice') return '额外骰'
  if (change.field === 'status_effects') return '效果'
  if (change.field === 'current_node') return '移动'
  return ATTR_LABELS[change.field] ?? change.field
}

function formatValue(val: unknown): string {
  if (Array.isArray(val)) return val.length === 0 ? '无' : val.join(', ')
  if (typeof val === 'boolean') return val ? '存活' : '阵亡'
  return String(val ?? '-')
}
</script>

<template>
  <div
    v-if="ruleError || (rolls && rolls.length > 0) || (stateChanges && stateChanges.length > 0)"
    class="mb-3.5 space-y-2"
  >
    <!-- 规则拦截提示牌 -->
    <div
      v-if="ruleError"
      class="inline-flex items-center gap-2 border border-[#c59f60]/45 bg-[#241c12] px-3 py-1.5 text-xs text-[#ebd29f]"
    >
      <AlertCircle class="h-3.5 w-3.5 shrink-0 text-[#c59f60]" />
      <span>操作无效：{{ ruleError }}</span>
    </div>

    <!-- 古典金属刻纹检定铭牌 -->
    <div
      v-for="(roll, idx) in rolls"
      :key="idx"
      class="animate-dice-pop flex flex-wrap items-center justify-between gap-2.5 border px-3.5 py-2 text-xs"
      :class="OUTCOME_META[roll.outcome]?.glowClass ?? 'border-[#e0ceb1]/15 bg-[#12100d]'"
    >
      <div class="flex flex-wrap items-center gap-2 font-mono-rpg text-[11.5px]">
        <span class="font-serif-rpg inline-flex items-center gap-1.5 text-xs font-bold text-[#f0e5d1]">
          <Dices class="h-3.5 w-3.5 text-[#c59f60]" />
          <span v-if="roll.actor_name" class="text-[#c59f60]">{{ roll.actor_name }} ·</span>
          {{ ATTR_LABELS[roll.attr_name] ?? roll.attr_name }}
        </span>

        <span
          class="border border-[#e0ceb1]/12 bg-[#0a0907] px-1.5 py-0.5"
          :class="
            roll.base_roll >= 99
              ? 'text-[#f2a6ac]'
              : roll.base_roll <= 5
                ? 'text-[#e5c78e]'
                : 'text-[#dfd6c7]'
          "
        >
          1d100={{ roll.base_roll }}
        </span>

        <span v-if="roll.difficulty !== 0" class="text-[#9a8f80]">
          {{ roll.difficulty > 0 ? `+${roll.difficulty}` : roll.difficulty }}
        </span>

        <span v-if="roll.extra_rolls.length > 0" class="text-[#e5c78e]">
          -({{ roll.extra_rolls.join('+') }})
        </span>

        <span
          v-for="(combo, cIdx) in roll.combos"
          :key="cIdx"
          class="inline-flex items-center gap-1 border border-[#c59f60]/40 bg-[#2a2114] px-1.5 py-0.5 text-[10.5px] text-[#f0d8a8]"
        >
          <Sparkles class="h-3 w-3 text-[#e5c78e]" />
          {{ COMBO_LABELS[combo.name] ?? combo.name }} -{{ combo.bonus }}
        </span>

        <ArrowRight class="h-3 w-3 text-[#7c7265]" />
        <span class="font-bold text-[#f5ebd6]">{{ roll.final_value }}</span>
        <span class="text-[#857b6e]">/ 阈值 {{ roll.attr_value }}</span>
      </div>

      <span
        class="border px-2.5 py-0.5 text-[11px] font-bold tracking-wider"
        :class="OUTCOME_META[roll.outcome]?.badgeClass"
      >
        {{ OUTCOME_META[roll.outcome]?.label ?? roll.outcome }}
      </span>
    </div>

    <!-- 状态与数值结算印记 -->
    <div v-if="stateChanges && stateChanges.length > 0" class="flex flex-wrap gap-1.5">
      <div
        v-for="(ch, idx) in stateChanges"
        :key="idx"
        class="font-mono-rpg inline-flex items-center gap-1.5 border px-2 py-0.5 text-[11px]"
        :class="
          typeof ch.delta === 'number'
            ? ch.delta < 0
              ? 'border-[#c2414b]/40 bg-[#241114] text-[#f2b1b7]'
              : 'border-[#4e8f6d]/40 bg-[#14241c] text-[#9ee0be]'
            : 'border-[#e0ceb1]/14 bg-[#14120f] text-[#cfc5b4]'
        "
      >
        <TrendingDown v-if="typeof ch.delta === 'number' && ch.delta < 0" class="h-3 w-3" />
        <TrendingUp v-else-if="typeof ch.delta === 'number' && ch.delta > 0" class="h-3 w-3" />
        <span v-if="ch.entity_name" class="font-sans text-[#9a8f80]">{{ ch.entity_name }}</span>
        <span class="font-sans font-semibold">{{ formatFieldLabel(ch) }}</span>
        <span>{{ formatValue(ch.before) }} → {{ formatValue(ch.after) }}</span>
        <span v-if="typeof ch.delta === 'number'" class="font-bold">
          ({{ ch.delta > 0 ? `+${ch.delta}` : ch.delta }})
        </span>
      </div>
    </div>
  </div>
</template>
