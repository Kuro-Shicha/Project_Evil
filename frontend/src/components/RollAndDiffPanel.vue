<script setup lang="ts">
import { AlertCircle, ArrowRight, Dices, Sparkles, TrendingDown, TrendingUp } from 'lucide-vue-next'
import {
  ATTR_LABELS,
  COMBO_LABELS,
  OUTCOME_META,
  type RollDetail,
  type StateChange,
} from '../types/game'
import { formatStateFieldLabel, formatStateValue } from '../utils/gameFormat'

defineProps<{
  rolls?: RollDetail[]
  stateChanges?: StateChange[]
  ruleError?: string
}>()

// 像素风检定结果配色（实色徽章 + 彩色左边条，正文保持靛蓝）
const OUTCOME_PIXEL: Record<string, { row: string; badge: string }> = {
  critical_success: {
    row: 'border-[#1a1c2c] border-l-[#ffec27] bg-[#ffec27]',
    badge: 'bg-[#1a1c2c] text-[#ffec27]',
  },
  success: {
    row: 'border-[#1a1c2c] border-l-[#00e436] bg-white',
    badge: 'bg-[#00e436] text-[#1a1c2c]',
  },
  hard_success: {
    row: 'border-[#1a1c2c] border-l-[#29adff] bg-white',
    badge: 'bg-[#29adff] text-white',
  },
  failure: {
    row: 'border-[#1a1c2c]/40 border-l-[#1a1c2c]/40 bg-[#f4f4f4]',
    badge: 'border-2 border-[#1a1c2c]/40 bg-white text-[#1a1c2c]/60',
  },
  critical_failure: {
    row: 'border-[#ff004d] border-l-[#ff004d] bg-white',
    badge: 'bg-[#ff004d] text-white',
  },
}

function formatFieldLabel(change: StateChange): string {
  return formatStateFieldLabel(change.field, '移动')
}

const formatValue = formatStateValue
</script>

<template>
  <div
    v-if="ruleError || (rolls && rolls.length > 0) || (stateChanges && stateChanges.length > 0)"
    class="mb-3.5 space-y-2"
  >
    <!-- 规则拦截提示牌 -->
    <div
      v-if="ruleError"
      class="inline-flex items-center gap-2 border-2 border-[#1a1c2c] bg-[#ffec27] px-3 py-1.5 text-xs font-bold text-[#1a1c2c]"
    >
      <AlertCircle class="h-3.5 w-3.5 shrink-0 text-[#1a1c2c]" />
      <span>操作无效：{{ ruleError }}</span>
    </div>

    <!-- 历史检定记录（像素硬边行 + 实色结果徽章） -->
    <div
      v-for="(roll, idx) in rolls"
      :key="idx"
      class="flex flex-wrap items-center justify-between gap-2 border-2 border-l-4 px-3 py-1.5 text-xs"
      :class="OUTCOME_PIXEL[roll.outcome]?.row ?? 'border-[#1a1c2c]/40 border-l-[#1a1c2c]/40 bg-white'"
    >
      <div class="flex flex-wrap items-center gap-2 font-mono-rpg text-[11.5px]">
        <span class="font-serif-rpg inline-flex items-center gap-1.5 text-xs font-bold text-[#1a1c2c]">
          <Dices class="h-3.5 w-3.5 text-[#ff004d]" />
          <span v-if="roll.actor_name" class="text-[#ff004d]">{{ roll.actor_name }} ·</span>
          {{ ATTR_LABELS[roll.attr_name] ?? roll.attr_name }}
        </span>

        <span
          class="border-2 border-[#1a1c2c] px-1.5 py-0.5"
          :class="
            roll.base_roll >= 99
              ? 'bg-[#ff004d] font-bold text-white'
              : roll.base_roll <= 5
                ? 'bg-[#ffec27] font-bold text-[#1a1c2c]'
                : 'bg-white text-[#1a1c2c]'
          "
        >
          1d100={{ roll.base_roll }}
        </span>

        <span v-if="roll.difficulty !== 0" class="text-[#1a1c2c]/60">
          {{ roll.difficulty > 0 ? `+${roll.difficulty}` : roll.difficulty }}
        </span>

        <span v-if="roll.extra_rolls.length > 0" class="font-bold text-[#ff004d]">
          -({{ roll.extra_rolls.join('+') }})
        </span>

        <span
          v-for="(combo, cIdx) in roll.combos"
          :key="cIdx"
          class="inline-flex items-center gap-1 border-2 border-[#1a1c2c] bg-[#ffec27] px-1.5 py-0.5 text-[10.5px] font-bold text-[#1a1c2c]"
        >
          <Sparkles class="h-3 w-3 text-[#1a1c2c]" />
          {{ COMBO_LABELS[combo.name] ?? combo.name }} -{{ combo.bonus }}
        </span>

        <ArrowRight class="h-3 w-3 text-[#1a1c2c]/60" />
        <span class="font-bold text-[#1a1c2c]">{{ roll.final_value }}</span>
        <span class="text-[#1a1c2c]/60">/ 阈值 {{ roll.attr_value }}</span>
      </div>

      <span
        class="px-2.5 py-0.5 text-[11px] font-bold uppercase tracking-wider"
        :class="OUTCOME_PIXEL[roll.outcome]?.badge ?? 'bg-[#1a1c2c] text-white'"
      >
        {{ OUTCOME_META[roll.outcome]?.label ?? roll.outcome }}
      </span>
    </div>

    <!-- 状态与数值结算印记 -->
    <div v-if="stateChanges && stateChanges.length > 0" class="flex flex-wrap gap-1.5">
      <div
        v-for="(ch, idx) in stateChanges"
        :key="idx"
        class="font-mono-rpg inline-flex items-center gap-1.5 border-2 px-2 py-0.5 text-[11px]"
        :class="
          typeof ch.delta === 'number'
            ? ch.delta < 0
              ? 'border-[#ff004d] bg-white font-bold text-[#ff004d]'
              : 'border-[#1a1c2c] bg-[#00e436] text-[#1a1c2c]'
            : 'border-[#1a1c2c]/40 bg-[#f4f4f4] text-[#1a1c2c]'
        "
      >
        <TrendingDown v-if="typeof ch.delta === 'number' && ch.delta < 0" class="h-3 w-3" />
        <TrendingUp v-else-if="typeof ch.delta === 'number' && ch.delta > 0" class="h-3 w-3" />
        <span v-if="ch.entity_name" class="font-sans text-[#1a1c2c]/60">{{ ch.entity_name }}</span>
        <span class="font-sans font-semibold">{{ formatFieldLabel(ch) }}</span>
        <span>{{ formatValue(ch.before) }} → {{ formatValue(ch.after) }}</span>
        <span v-if="typeof ch.delta === 'number'" class="font-bold">
          ({{ ch.delta > 0 ? `+${ch.delta}` : ch.delta }})
        </span>
      </div>
    </div>
  </div>
</template>