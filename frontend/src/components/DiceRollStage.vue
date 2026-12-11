<script setup lang="ts">
import {
  AlertCircle,
  ArrowRight,
  Dices,
  Sparkles,
  TrendingDown,
  TrendingUp,
} from 'lucide-vue-next'
import { computed, onUnmounted, reactive, ref, watch } from 'vue'
import {
  ATTR_LABELS,
  COMBO_LABELS,
  OUTCOME_META,
  type CheckOutcome,
  type RollDetail,
  type StateChange,
} from '../types/game'
import { formatStateFieldLabel, formatStateValue } from '../utils/gameFormat'

const props = defineProps<{
  rolls: RollDetail[]
  stateChanges: StateChange[]
  ruleError?: string
  turnKey: string
  isPending?: boolean
}>()

interface AnimatedRollState {
  phase: 'rolling' | 'modifiers' | 'verdict'
  displayBase: number
  displayExtras: number[]
  displayFinal: number
}

const animStates = reactive<AnimatedRollState[]>([])
const showStateChanges = ref(false)
const pendingTick = ref(42)

let rafId: number | null = null
let pendingRafId: number | null = null

function stopAnimations() {
  if (rafId !== null) {
    cancelAnimationFrame(rafId)
    rafId = null
  }
}

function stopPendingLoop() {
  if (pendingRafId !== null) {
    cancelAnimationFrame(pendingRafId)
    pendingRafId = null
  }
}

function startPendingLoop() {
  stopPendingLoop()
  let lastSwap = 0
  const tick = (now: number) => {
    if (now - lastSwap >= 75) {
      pendingTick.value = Math.floor(Math.random() * 100) + 1
      lastSwap = now
    }
    pendingRafId = requestAnimationFrame(tick)
  }
  pendingRafId = requestAnimationFrame(tick)
}

function finishImmediately() {
  stopAnimations()
  props.rolls.forEach((roll, idx) => {
    animStates[idx] = {
      phase: 'verdict',
      displayBase: roll.base_roll,
      displayExtras: [...roll.extra_rolls],
      displayFinal: roll.final_value,
    }
  })
  showStateChanges.value = true
}

function runRollAnimation(rolls: RollDetail[]) {
  stopAnimations()
  animStates.splice(0, animStates.length)

  if (rolls.length === 0) {
    showStateChanges.value = true
    return
  }

  showStateChanges.value = false
  rolls.forEach((roll) => {
    animStates.push({
      phase: 'rolling',
      displayBase: Math.floor(Math.random() * 100) + 1,
      displayExtras: roll.extra_dice.map((sides) => Math.floor(Math.random() * Math.max(2, sides)) + 1),
      displayFinal: roll.base_roll,
    })
  })

  const startTime = performance.now()
  const staggerMs = 150
  const rollDurationMs = 620
  const modDurationMs = 280
  const lastSwapTimes = rolls.map(() => 0)

  const step = (now: number) => {
    let allDone = true

    for (let i = 0; i < rolls.length; i += 1) {
      const roll = rolls[i]
      const st = animStates[i]
      if (!st) continue

      const elapsed = now - startTime - i * staggerMs
      if (elapsed < 0) {
        allDone = false
        continue
      }

      if (elapsed < rollDurationMs) {
        allDone = false
        st.phase = 'rolling'
        const progress = elapsed / rollDurationMs
        // 缓出减速：起初快速翻滚，临近停定前逐帧变慢
        const interval = 35 + progress * progress * 120
        if (now - lastSwapTimes[i] >= interval) {
          st.displayBase = Math.floor(Math.random() * 100) + 1
          st.displayExtras = roll.extra_dice.map(
            (sides) => Math.floor(Math.random() * Math.max(2, sides)) + 1,
          )
          lastSwapTimes[i] = now
        }
      } else if (elapsed < rollDurationMs + modDurationMs) {
        allDone = false
        st.phase = 'modifiers'
        st.displayBase = roll.base_roll
        st.displayExtras = [...roll.extra_rolls]
        st.displayFinal = roll.final_value
      } else {
        st.phase = 'verdict'
        st.displayBase = roll.base_roll
        st.displayExtras = [...roll.extra_rolls]
        st.displayFinal = roll.final_value
      }
    }

    if (allDone) {
      showStateChanges.value = true
      rafId = null
    } else {
      rafId = requestAnimationFrame(step)
    }
  }

  rafId = requestAnimationFrame(step)
}

watch(
  () => [props.turnKey, props.rolls.length] as const,
  () => {
    if (props.rolls.length > 0) {
      stopPendingLoop()
      runRollAnimation(props.rolls)
    } else {
      stopAnimations()
      animStates.splice(0, animStates.length)
      showStateChanges.value = true
    }
  },
  { immediate: true },
)

watch(
  () => props.isPending && props.rolls.length === 0,
  (waiting) => {
    if (waiting) {
      startPendingLoop()
    } else {
      stopPendingLoop()
    }
  },
  { immediate: true },
)

onUnmounted(() => {
  stopAnimations()
  stopPendingLoop()
})

const isAnyAnimating = computed(() => animStates.some((s) => s.phase !== 'verdict'))

function outcomeAccentClass(outcome: CheckOutcome): string {
  if (outcome === 'critical_success') return 'border-[#ffec27] text-[#ffec27]'
  if (outcome === 'success') return 'border-[#00e436] text-[#00e436]'
  if (outcome === 'hard_success') return 'border-[#29adff] text-[#29adff]'
  if (outcome === 'critical_failure') return 'border-[#ff004d] text-[#ff004d]'
  return 'border-white/40 text-white/60'
}

function barFillClass(outcome: CheckOutcome): string {
  if (outcome === 'critical_success') return 'bg-[#ffec27]'
  if (outcome === 'success') return 'bg-[#00e436]'
  if (outcome === 'hard_success') return 'bg-[#29adff]'
  if (outcome === 'critical_failure') return 'bg-[#ff004d]'
  return 'bg-white/40'
}

function clampPct(val: number): number {
  return Math.max(0, Math.min(100, val))
}

function formatFieldLabel(change: StateChange): string {
  return formatStateFieldLabel(change.field, '位置')
}

const formatValue = formatStateValue
</script>

<template>
  <div
    class="select-none bg-[#1a1c2c] text-white"
    :class="isAnyAnimating ? 'cursor-pointer' : ''"
    :title="isAnyAnimating ? '点击跳过骰子动画' : undefined"
    @click="isAnyAnimating && finishImmediately()"
  >
    <!-- 规则拦截错误提示 -->
    <div
      v-if="ruleError"
      class="flex items-center gap-2 border-b-4 border-[#1a1c2c] bg-[#ff004d] px-4 py-2 text-xs font-bold text-white"
    >
      <AlertCircle class="h-3.5 w-3.5 shrink-0 text-white" />
      <span>{{ ruleError }}</span>
    </div>

    <!-- 等待 AI 规划并掷骰时的过渡动画 -->
    <div
      v-if="isPending && rolls.length === 0 && !ruleError"
      class="flex items-center justify-between gap-4 px-4 py-3"
    >
      <div class="flex items-center gap-3">
        <div
          class="font-mono-rpg flex h-10 w-14 items-center justify-center border-2 border-[#ffec27] bg-[#1a1c2c] text-lg font-bold text-[#ffec27]"
        >
          {{ String(pendingTick).padStart(2, '0') }}
        </div>
        <div>
          <div class="flex items-center gap-1.5 text-xs font-semibold text-white">
            <Dices class="pixel-blink h-3.5 w-3.5 text-[#ffec27]" />
            正在判定行动与掷骰
          </div>
          <div class="font-mono-rpg mt-0.5 text-[11px] text-white/60">
            1d100 结算中
          </div>
        </div>
      </div>
    </div>

    <!-- 骰子判定明细与动画行 -->
    <div v-else-if="rolls.length > 0" class="divide-y-2 divide-white/20">
      <div
        v-for="(roll, idx) in rolls"
        :key="`${turnKey}-${idx}`"
        class="px-4 py-3"
      >
        <div class="flex flex-wrap items-center justify-between gap-3">
          <!-- 左侧：行动者 + 1d100 翻滚数字盒 + 修正链 -->
          <div class="flex flex-wrap items-center gap-2.5">
            <!-- 1d100 主骰盒 -->
            <div
              class="font-mono-rpg flex h-10 w-14 shrink-0 flex-col items-center justify-center border-2"
              :class="
                animStates[idx]?.phase === 'rolling'
                  ? 'border-[#ffec27] bg-[#1a1c2c] text-[#ffec27]'
                  : animStates[idx]?.phase === 'verdict'
                    ? outcomeAccentClass(roll.outcome) + ' bg-[#1a1c2c]'
                    : 'border-white/40 bg-[#1a1c2c] text-white'
              "
            >
              <span class="text-[8.5px] leading-none text-white/60">1d100</span>
              <span class="text-base font-bold leading-tight">
                {{ String(animStates[idx]?.displayBase ?? roll.base_roll).padStart(2, '0') }}
              </span>
            </div>

            <!-- 判定主体与算式 -->
            <div class="min-w-0">
              <div class="flex items-center gap-1.5 text-xs font-semibold text-white">
                <Dices
                  class="h-3.5 w-3.5 shrink-0 text-[#ffec27]"
                  :class="animStates[idx]?.phase === 'rolling' ? 'pixel-blink' : ''"
                />
                <span v-if="roll.actor_name" class="text-[#ffec27]">{{ roll.actor_name }}</span>
                <span class="text-white/40">·</span>
                <span>{{ ATTR_LABELS[roll.attr_name] ?? roll.attr_name }}检定</span>
              </div>

              <!-- 算式拆解：基础骰 + 难度 - 额外骰 - 组合 = 终值 / 阈值 -->
              <div class="font-mono-rpg mt-1 flex flex-wrap items-center gap-1.5 text-[11.5px] text-white/60">
                <span class="text-white">
                  {{ animStates[idx]?.displayBase ?? roll.base_roll }}
                </span>

                <template v-if="animStates[idx]?.phase !== 'rolling'">
                  <span v-if="roll.difficulty !== 0">
                    {{ roll.difficulty > 0 ? `+ ${roll.difficulty}(难度)` : `- ${Math.abs(roll.difficulty)}` }}
                  </span>

                  <span
                    v-if="roll.extra_rolls.length > 0"
                    class="text-[#ffec27]"
                  >
                    - ({{ (animStates[idx]?.displayExtras ?? roll.extra_rolls).join('+') }})
                  </span>

                  <span
                    v-for="(combo, cIdx) in roll.combos"
                    :key="cIdx"
                    class="inline-flex items-center gap-1 text-[#ffec27]"
                  >
                    <Sparkles class="h-3 w-3" />
                    -{{ combo.bonus }}({{ COMBO_LABELS[combo.name] ?? combo.name }})
                  </span>
                </template>

                <template v-if="animStates[idx]?.phase === 'verdict'">
                  <ArrowRight class="h-3 w-3 text-white/40" />
                  <span class="text-sm font-bold text-white">
                    {{ roll.final_value }}
                  </span>
                  <span class="text-white/60">/ 阈值 {{ roll.attr_value }}</span>
                </template>
              </div>
            </div>
          </div>

          <!-- 右侧：判定结论印章 -->
          <div class="shrink-0">
            <span
              v-if="animStates[idx]?.phase === 'verdict'"
              class="animate-verdict-stamp inline-block border-2 px-2.5 py-0.5 text-xs font-bold tracking-wider"
              :class="outcomeAccentClass(roll.outcome)"
            >
              {{ OUTCOME_META[roll.outcome]?.label ?? roll.outcome }}
            </span>
            <span
              v-else
              class="font-mono-rpg pixel-blink text-[11px] text-white/60"
            >
              判定中
            </span>
          </div>
        </div>

        <!-- 阈值对比标尺（直观呈现终值与属性阈值距离） -->
        <div class="mt-2">
          <div class="relative h-1.5 w-full bg-white/20">
            <!-- 属性阈值刻度线 -->
            <div
              class="absolute top-[-3px] bottom-[-3px] z-10 w-[2px] bg-[#ffec27]"
              :style="{ left: `${clampPct(roll.attr_value)}%` }"
              :title="`属性阈值 ${roll.attr_value}`"
            />
            <!-- 最终点数进度条 -->
            <div
              class="h-full"
              :class="
                animStates[idx]?.phase === 'verdict'
                  ? barFillClass(roll.outcome)
                  : 'bg-white/40'
              "
              :style="{
                width: `${clampPct(
                  animStates[idx]?.phase === 'verdict'
                    ? roll.final_value
                    : (animStates[idx]?.displayBase ?? roll.base_roll),
                )}%`,
              }"
            />
          </div>
        </div>
      </div>
    </div>

    <!-- 状态与数值变化条（清晰呈现 HP/MP/异常状态变动） -->
    <div
      v-if="showStateChanges && stateChanges.length > 0"
      class="flex flex-wrap items-center gap-x-4 gap-y-1.5 border-t-2 border-white/20 bg-white/10 px-4 py-2 text-[11.5px]"
    >
      <div
        v-for="(ch, idx) in stateChanges"
        :key="idx"
        class="font-mono-rpg inline-flex items-center gap-1"
        :class="
          typeof ch.delta === 'number'
            ? ch.delta < 0
              ? 'text-[#ff004d]'
              : 'text-[#00e436]'
            : 'text-white/80'
        "
      >
        <TrendingDown v-if="typeof ch.delta === 'number' && ch.delta < 0" class="h-3 w-3 shrink-0" />
        <TrendingUp v-else-if="typeof ch.delta === 'number' && ch.delta > 0" class="h-3 w-3 shrink-0" />
        <span v-if="ch.entity_name" class="font-sans text-white/60">{{ ch.entity_name }}</span>
        <span class="font-sans font-semibold">{{ formatFieldLabel(ch) }}</span>
        <span>{{ formatValue(ch.before) }} → {{ formatValue(ch.after) }}</span>
        <span v-if="typeof ch.delta === 'number'" class="font-bold">
          ({{ ch.delta > 0 ? `+${ch.delta}` : ch.delta }})
        </span>
      </div>
    </div>
  </div>
</template>

<style scoped>
@keyframes verdict-stamp {
  0% {
    transform: scale(1.18);
    opacity: 0;
  }
  100% {
    transform: scale(1);
    opacity: 1;
  }
}

.animate-verdict-stamp {
  animation: verdict-stamp 0.18s steps(2, end) both;
}
</style>