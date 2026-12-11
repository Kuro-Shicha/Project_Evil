<script setup lang="ts">
import {
  AlertCircle,
  ArrowLeft,
  Crosshair,
  Crown,
  Dices,
  Flame,
  FlaskConical,
  Heart,
  Map,
  Send,
  Shield,
  Skull,
  Sparkles,
  Sword,
  Swords,
  Trophy,
  Wand2,
  Wind,
  X,
  Zap,
} from 'lucide-vue-next'
import { computed, nextTick, ref, watch } from 'vue'
import { useGameStore } from '../stores/gameStore'
import {
  ATTR_LABELS,
  SYNERGY_ROLE_META,
  type Entity,
  type PlacedItem,
  type Skill,
} from '../types/game'
import {
  ATTR_KEYS as attrKeys,
  attrDelta,
  barPercent,
  isBuffEffect,
} from '../utils/gameFormat'
import DiceRollStage from './DiceRollStage.vue'
import PendingSkillBanner from './PendingSkillBanner.vue'

const emit = defineEmits<{
  openSettlement: []
}>()

const store = useGameStore()

const player = computed(() => store.snapshot?.player ?? null)
const currentNode = computed(() => store.snapshot?.current_node ?? null)
const enemies = computed(() => store.snapshot?.node_enemies ?? [])
const aliveEnemies = computed(() => enemies.value.filter((e) => e.is_alive))

const selectedTargetId = ref<string | null>(null)
const actionInput = ref('')
const logScrollRef = ref<HTMLElement | null>(null)

// 自动选中第一个存活敌人
watch(
  aliveEnemies,
  (list) => {
    if (list.length === 0) {
      selectedTargetId.value = null
      return
    }
    if (!selectedTargetId.value || !list.some((e) => e.entity_id === selectedTargetId.value)) {
      selectedTargetId.value = list[0].entity_id
    }
  },
  { immediate: true },
)

const selectedTarget = computed<Entity | null>(
  () =>
    aliveEnemies.value.find((e) => e.entity_id === selectedTargetId.value) ??
    aliveEnemies.value[0] ??
    null,
)

// 敏捷先攻顺序（与后端规则一致）
const initiativeOrder = computed(() => {
  if (!player.value) return []
  const pDex = player.value.effective_attributes.dexterity
  const faster = aliveEnemies.value
    .filter((e) => e.effective_attributes.dexterity > pDex)
    .sort((a, b) => b.effective_attributes.dexterity - a.effective_attributes.dexterity)
  const slower = aliveEnemies.value
    .filter((e) => e.effective_attributes.dexterity <= pDex)
    .sort((a, b) => b.effective_attributes.dexterity - a.effective_attributes.dexterity)

  return [
    ...faster.map((e) => ({
      id: e.entity_id,
      name: e.name,
      dex: e.effective_attributes.dexterity,
      isPlayer: false,
    })),
    {
      id: player.value.entity_id,
      name: player.value.name,
      dex: pDex,
      isPlayer: true,
    },
    ...slower.map((e) => ({
      id: e.entity_id,
      name: e.name,
      dex: e.effective_attributes.dexterity,
      isPlayer: false,
    })),
  ]
})

const consumables = computed<PlacedItem[]>(() => {
  const items = player.value?.inventory?.items ?? []
  return items.filter(
    (p) =>
      p.item.item_type === 'consumable' ||
      (p.item.heal_hp ?? 0) > 0 ||
      (p.item.heal_mp ?? 0) > 0,
  )
})

const skills = computed(() => player.value?.skills ?? [])
const pendingSkills = computed(() => player.value?.pending_skills ?? [])

const latestTurn = computed(() =>
  store.combatTurnLogs.length > 0
    ? store.combatTurnLogs[store.combatTurnLogs.length - 1]
    : null,
)

const isDefeat = computed(() => store.isDefeat)
const isVictory = computed(() => store.isVictory)
const isCombatWon = computed(
  () => !store.isCombatActive && !isDefeat.value && Boolean(player.value?.is_alive),
)

const canAct = computed(
  () =>
    store.isCombatActive &&
    !store.isStreaming &&
    !store.isCombatActing &&
    Boolean(player.value?.is_alive),
)

// 提取最新回合中各实体的 HP/MP 瞬时变化，用于血条旁的数值浮动反馈
const latestEntityDeltas = computed(() => {
  const map: Record<string, { hp?: number; mp?: number }> = {}
  const changes = latestTurn.value?.stateChanges ?? []
  for (const ch of changes) {
    if (!ch.entity_id || typeof ch.delta !== 'number' || ch.delta === 0) continue
    if (ch.field === 'hp' || ch.field === 'mp') {
      if (!map[ch.entity_id]) map[ch.entity_id] = {}
      map[ch.entity_id][ch.field] = (map[ch.entity_id][ch.field] ?? 0) + ch.delta
    }
  }
  return map
})

watch(
  () =>
    store.combatTurnLogs
      .map((t) => `${t.id}:${t.narrative.length}:${t.rolls.length}`)
      .join('|'),
  () => {
    nextTick(() => {
      if (logScrollRef.value) {
        logScrollRef.value.scrollTop = logScrollRef.value.scrollHeight
      }
    })
  },
)

function isSkillSynergyReady(skill: Skill): boolean {
  if (!player.value || (skill.current_cooldown ?? 0) > 0) return false
  const role = skill.synergy_role ?? 'setup'
  if (role === 'detonate') {
    const tgt = selectedTarget.value
    return Boolean(
      tgt && tgt.status_effects.some((ef) => Object.values(ef.modifier || {}).some((v) => v < 0)),
    )
  }
  if (role === 'echo') {
    return Boolean(player.value.last_skill_id && player.value.last_skill_id !== skill.skill_id)
  }
  if (role === 'sustain') {
    const hasBuff = player.value.status_effects.some((ef) =>
      Object.values(ef.modifier || {}).some((v) => v > 0),
    )
    return (
      hasBuff ||
      Boolean(player.value.last_skill_id && player.value.last_skill_id !== skill.skill_id)
    )
  }
  return false
}

function effectiveSkillMpCost(skill: Skill): number {
  if (
    skill.synergy_role === 'echo' &&
    player.value?.last_skill_id &&
    player.value.last_skill_id !== skill.skill_id
  ) {
    return Math.max(2, Math.floor(skill.mp_cost / 2))
  }
  return skill.mp_cost
}

function canCastSkill(skill: Skill): boolean {
  if (!canAct.value || !player.value) return false
  if ((skill.current_cooldown ?? 0) > 0) return false
  if (player.value.mp < effectiveSkillMpCost(skill)) return false
  if (skill.target_type === 'enemy' && !selectedTarget.value) return false
  return true
}

function submitFreeAction() {
  const val = actionInput.value.trim()
  if (!val || !canAct.value) return
  actionInput.value = ''
  void store.sendCombatAction(val)
}

function triggerBasicAttack(attrName: 'strength' | 'dexterity' | 'intelligence') {
  if (!canAct.value || !selectedTarget.value) return
  if (attrName === 'intelligence' && (player.value?.mp ?? 0) < 10) return
  void store.performCombatAttack(selectedTarget.value.entity_id, attrName)
}

function triggerSkill(skill: Skill) {
  if (!canCastSkill(skill)) return
  const targetId = skill.target_type === 'enemy' ? selectedTarget.value?.entity_id : null
  void store.performCombatSkill(skill.skill_id, targetId)
}

function triggerItem(placed: PlacedItem) {
  if (!canAct.value) return
  void store.performCombatUseItem(placed.item.item_id)
}
</script>

<template>
  <section
    v-if="player"
    class="flex min-h-0 flex-1 flex-col bg-[#f4f4f4] text-[#1a1c2c]"
  >
    <!-- 顶部战斗态势栏（4px 粗底线分隔） -->
    <div
      class="flex shrink-0 flex-wrap items-center justify-between gap-3 border-b-4 border-[#1a1c2c] bg-white px-4 py-2"
    >
      <div class="flex min-w-0 flex-wrap items-center gap-2.5">
        <Swords class="h-4 w-4 shrink-0 text-[#ff004d]" />
        <h2 class="font-serif-rpg truncate text-sm font-bold text-[#1a1c2c]">
          {{ currentNode?.active_event?.title || currentNode?.node_name || '遭遇战' }}
        </h2>

        <span
          v-if="currentNode?.is_boss_node"
          class="inline-flex items-center gap-1 border-2 border-[#1a1c2c] bg-[#ffec27] px-1.5 py-0.5 text-[10.5px] font-bold text-[#1a1c2c]"
        >
          <Crown class="h-3 w-3" />
          首领
        </span>

        <span
          v-if="currentNode"
          class="font-mono-rpg text-xs text-[#1a1c2c]/60"
        >
          难度 +{{ currentNode.difficulty }}
        </span>
      </div>

      <!-- 敏捷先攻顺序 -->
      <div
        v-if="initiativeOrder.length > 0 && store.isCombatActive"
        class="hidden items-center gap-2 text-xs lg:flex"
      >
        <span class="text-[11px] text-[#1a1c2c]/60">先攻</span>
        <template v-for="(unit, idx) in initiativeOrder" :key="unit.id">
          <span v-if="idx > 0" class="text-[#1a1c2c]/40">/</span>
          <span
            class="inline-flex items-baseline gap-1"
            :class="unit.isPlayer ? 'font-bold text-[#ff004d]' : 'text-[#1a1c2c]'"
          >
            <span>{{ unit.name }}</span>
            <span class="font-mono-rpg text-[10.5px] text-[#1a1c2c]/60">{{ unit.dex }}</span>
          </span>
        </template>
      </div>

      <button
        type="button"
        class="inline-flex items-center gap-1.5 px-3 py-1 text-xs"
        :class="isCombatWon ? 'crpg-btn-brass' : 'crpg-btn-ghost'"
        @click="store.closeCombatView()"
      >
        <ArrowLeft v-if="isCombatWon" class="h-3.5 w-3.5" />
        <Map v-else class="h-3.5 w-3.5" />
        {{ isCombatWon ? '返回地图' : '查看地图' }}
      </button>
    </div>

    <!-- 主体三栏：左 角色状态 | 中 骰子判定台 + AI 战斗叙事 | 右 敌方目标 -->
    <div
      class="grid min-h-0 flex-1 grid-cols-1 overflow-y-auto lg:grid-cols-[270px_minmax(0,1fr)_300px] lg:divide-x-2 lg:divide-[#1a1c2c] lg:overflow-hidden xl:grid-cols-[290px_minmax(0,1fr)_330px]"
    >
      <!-- 左栏：玩家状态 -->
      <aside class="flex min-h-0 flex-col divide-y-2 divide-[#1a1c2c]/20 bg-white lg:overflow-y-auto">
        <!-- 角色名与血蓝槽 -->
        <div class="space-y-3 p-4">
          <div class="flex items-center justify-between gap-2">
            <h3 class="font-serif-rpg truncate text-base font-bold text-[#1a1c2c]">
              {{ player.name }}
            </h3>
            <span
              v-if="!player.is_alive"
              class="border-2 border-[#1a1c2c] bg-[#ff004d] px-1.5 py-0.5 text-[10.5px] font-bold text-white"
            >
              已阵亡
            </span>
          </div>

          <!-- 生命值 -->
          <div>
            <div class="mb-1 flex items-center justify-between text-xs">
              <span class="flex items-center gap-1.5 text-[#1a1c2c]">
                <Heart class="h-3.5 w-3.5 text-[#ff004d]" />
                生命
              </span>
              <div class="font-mono-rpg flex items-center gap-1.5">
                <span
                  v-if="latestEntityDeltas[player.entity_id]?.hp"
                  :key="`p-hp-${latestTurn?.id}`"
                  class="animate-delta-pop px-1 text-[11px] font-bold"
                  :class="
                    (latestEntityDeltas[player.entity_id]?.hp ?? 0) < 0
                      ? 'bg-[#ff004d] text-white'
                      : 'bg-[#00e436] text-[#1a1c2c]'
                  "
                >
                  {{
                    (latestEntityDeltas[player.entity_id]?.hp ?? 0) > 0
                      ? `+${latestEntityDeltas[player.entity_id]?.hp}`
                      : latestEntityDeltas[player.entity_id]?.hp
                  }}
                </span>
                <span class="font-bold text-[#1a1c2c]">
                  {{ player.hp }}<span class="font-normal text-[#1a1c2c]/45">/{{ player.max_hp }}</span>
                </span>
              </div>
            </div>
            <div class="rpg-bar-track h-2.5 w-full">
              <div
                class="h-full bg-[#00e436]"
                :style="{ width: `${barPercent(player.hp, player.max_hp)}%` }"
              />
            </div>
          </div>

          <!-- 魔力值 -->
          <div>
            <div class="mb-1 flex items-center justify-between text-xs">
              <span class="flex items-center gap-1.5 text-[#1a1c2c]">
                <Sparkles class="h-3.5 w-3.5 text-[#29adff]" />
                魔力
              </span>
              <div class="font-mono-rpg flex items-center gap-1.5">
                <span
                  v-if="latestEntityDeltas[player.entity_id]?.mp"
                  :key="`p-mp-${latestTurn?.id}`"
                  class="animate-delta-pop px-1 text-[11px] font-bold"
                  :class="
                    (latestEntityDeltas[player.entity_id]?.mp ?? 0) < 0
                      ? 'bg-[#29adff] text-white'
                      : 'bg-[#00e436] text-[#1a1c2c]'
                  "
                >
                  {{
                    (latestEntityDeltas[player.entity_id]?.mp ?? 0) > 0
                      ? `+${latestEntityDeltas[player.entity_id]?.mp}`
                      : latestEntityDeltas[player.entity_id]?.mp
                  }}
                </span>
                <span class="font-bold text-[#1a1c2c]">
                  {{ player.mp }}<span class="font-normal text-[#1a1c2c]/45">/{{ player.max_mp }}</span>
                </span>
              </div>
            </div>
            <div class="rpg-bar-track h-2.5 w-full">
              <div
                class="h-full bg-[#29adff]"
                :style="{ width: `${barPercent(player.mp, player.max_mp)}%` }"
              />
            </div>
          </div>
        </div>

        <!-- 六维有效属性 -->
        <div class="grid grid-cols-2 gap-x-4 gap-y-2 p-4">
          <div
            v-for="key in attrKeys"
            :key="key"
            class="flex items-baseline justify-between border-b-2 border-[#1a1c2c]/20 pb-1"
          >
            <span class="text-xs text-[#1a1c2c]/60">{{ ATTR_LABELS[key] }}</span>
            <div class="font-mono-rpg flex items-baseline gap-1">
              <span
                class="text-sm font-bold"
                :class="
                  attrDelta(player, key) < 0
                    ? 'text-[#ff004d]'
                    : 'text-[#1a1c2c]'
                "
              >
                {{ player.effective_attributes[key] }}
              </span>
              <span
                v-if="attrDelta(player, key) !== 0"
                class="px-0.5 text-[10.5px] font-bold"
                :class="
                  attrDelta(player, key) < 0
                    ? 'bg-[#ff004d] text-white'
                    : 'bg-[#00e436] text-[#1a1c2c]'
                "
              >
                {{ attrDelta(player, key) > 0 ? `+${attrDelta(player, key)}` : attrDelta(player, key) }}
              </span>
            </div>
          </div>
        </div>

        <!-- 额外骰池 -->
        <div class="p-4">
          <div class="mb-2 flex items-center justify-between text-xs text-[#1a1c2c]/60">
            <span class="flex items-center gap-1.5">
              <Dices class="h-3.5 w-3.5 text-[#ff004d]" />
              额外骰池
            </span>
            <span class="font-mono-rpg">{{ player.extra_dice.length }}/5</span>
          </div>
          <div class="flex items-center gap-1.5">
            <span
              v-for="idx in 5"
              :key="idx"
              class="font-mono-rpg flex h-6 min-w-[30px] items-center justify-center border-2 px-1.5 text-[11px]"
              :class="
                player.extra_dice[idx - 1]
                  ? 'border-[#1a1c2c] bg-[#ffec27] font-bold text-[#1a1c2c]'
                  : 'border-dashed border-[#1a1c2c]/40 text-[#1a1c2c]/40'
              "
            >
              {{ player.extra_dice[idx - 1] ? `d${player.extra_dice[idx - 1]}` : '·' }}
            </span>
          </div>
        </div>

        <!-- 当前状态效果 -->
        <div class="p-4">
          <div class="mb-2 text-xs text-[#1a1c2c]/60">状态效果</div>
          <div v-if="player.status_effects.length === 0" class="text-xs text-[#1a1c2c]/45">
            无
          </div>
          <div v-else class="space-y-1.5">
            <div
              v-for="(ef, idx) in player.status_effects"
              :key="`${ef.name}-${idx}`"
              class="flex items-center justify-between gap-2 text-xs text-[#1a1c2c]"
            >
              <span
                class="flex items-center gap-1.5 px-1 py-0.5"
                :class="isBuffEffect(ef.modifier) ? 'bg-[#00e436] text-[#1a1c2c]' : 'bg-[#ff004d] text-white'"
              >
                <Sparkles v-if="isBuffEffect(ef.modifier)" class="h-3 w-3 shrink-0" />
                <Flame v-else class="h-3 w-3 shrink-0" />
                <span class="font-medium">{{ ef.name }}</span>
              </span>
              <span class="font-mono-rpg text-[11px] text-[#1a1c2c]/60">
                {{
                  Object.entries(ef.modifier)
                    .map(([k, v]) => `${ATTR_LABELS[k] ?? k}${v > 0 ? `+${v}` : v}`)
                    .join(' ')
                }}{{ ef.duration > 0 ? ` · ${ef.duration}T` : '' }}
              </span>
            </div>
          </div>
        </div>
      </aside>

      <!-- 中栏：上方骰子判定动画台 + 下方 AI 沉浸式战斗对话叙事 -->
      <main class="flex min-h-[340px] flex-col overflow-hidden bg-white">
        <!-- 异常报错条 -->
        <div
          v-if="store.combatError"
          class="flex shrink-0 items-center justify-between gap-2 border-b-4 border-[#1a1c2c] bg-[#ff004d] px-4 py-2 text-xs font-bold text-white"
        >
          <span class="flex items-center gap-1.5">
            <AlertCircle class="h-3.5 w-3.5 shrink-0 text-white" />
            {{ store.combatError }}
          </span>
          <button
            type="button"
            class="text-white hover:text-[#ffec27]"
            @click="store.combatError = null"
          >
            <X class="h-3.5 w-3.5" />
          </button>
        </div>

        <!-- 战斗胜利 / 阵亡结算条 -->
        <div
          v-if="isCombatWon"
          class="shrink-0 border-b-4 border-[#1a1c2c] bg-[#ffec27] px-4 py-3"
        >
          <div class="flex flex-wrap items-center justify-between gap-3">
            <div class="flex items-center gap-2 text-sm font-bold text-[#1a1c2c]">
              <Trophy class="h-4 w-4 text-[#1a1c2c]" />
              <span>{{ isVictory ? '首领已击败，本局通关' : '战斗胜利' }}</span>
            </div>
            <div class="flex items-center gap-3">
              <button
                v-if="isVictory"
                type="button"
                class="crpg-btn-ghost px-3 py-1 text-xs"
                @click="emit('openSettlement')"
              >
                查看结算
              </button>
              <button
                type="button"
                class="crpg-btn-brass px-3.5 py-1 text-xs"
                @click="store.closeCombatView()"
              >
                返回地图
              </button>
            </div>
          </div>

          <!-- 技能栏已满时的新技能替换 -->
          <PendingSkillBanner
            v-if="pendingSkills.length > 0"
            :pending-skill="pendingSkills[0]"
            :skills="skills"
            variant="combat"
            @learn="store.learnSkill"
            @discard="store.discardSkill"
          />
        </div>

        <div
          v-else-if="isDefeat"
          class="flex shrink-0 items-center justify-between gap-3 border-b-4 border-[#1a1c2c] bg-[#ff004d] px-4 py-3"
        >
          <div class="flex items-center gap-2 text-sm font-bold text-white">
            <Skull class="h-4 w-4 text-white" />
            <span>角色已阵亡</span>
          </div>
          <button
            type="button"
            class="crpg-btn-ghost px-3.5 py-1 text-xs"
            @click="emit('openSettlement')"
          >
            查看结算
          </button>
        </div>

        <!-- 上半部：骰子判定动画台（深色游戏机屏幕） + 状态变化条 -->
        <div
          v-if="latestTurn"
          class="shrink-0 border-b-4 border-[#1a1c2c] bg-[#1a1c2c]"
        >
          <DiceRollStage
            :rolls="latestTurn.rolls"
            :state-changes="latestTurn.stateChanges"
            :rule-error="latestTurn.ruleError"
            :turn-key="latestTurn.id"
            :is-pending="latestTurn.streaming"
          />
        </div>

        <!-- 下半部：AI 实时战斗对话与叙事流 -->
        <div ref="logScrollRef" class="min-h-0 flex-1 overflow-y-auto px-5 py-4">
          <div
            v-if="store.combatTurnLogs.length === 0"
            class="space-y-2 py-4"
          >
            <p class="font-serif-rpg text-[15px] leading-relaxed text-[#1a1c2c]">
              {{ currentNode?.active_event?.description || currentNode?.description || '敌意逼近。' }}
            </p>
            <p class="text-xs text-[#1a1c2c]/60">
              可直接输入任意战斗行动，或点击下方指令开始回合。
            </p>
          </div>

          <div v-else class="space-y-5">
            <article
              v-for="entry in store.combatTurnLogs"
              :key="entry.id"
              class="space-y-1.5"
            >
              <!-- 玩家行动行 -->
              <div class="flex items-baseline justify-between gap-2 border-l-4 border-[#ff004d] pl-3">
                <p class="font-serif-rpg text-sm font-semibold text-[#1a1c2c]">
                  {{ entry.playerInput }}
                </p>
                <span class="font-mono-rpg shrink-0 text-[10.5px] text-[#1a1c2c]/45">
                  R{{ entry.round }} · {{ entry.timestamp }}
                </span>
              </div>

              <!-- AI 战斗叙事正文（流式逐字输出） -->
              <p
                v-if="entry.narrative || entry.streaming"
                class="font-serif-rpg whitespace-pre-wrap pl-3.5 text-[14.5px] leading-[1.85] text-[#1a1c2c]"
              >
                {{ entry.narrative }}
                <span
                  v-if="entry.streaming"
                  class="pixel-blink ml-1 inline-block h-4 w-1.5 bg-[#ff004d] align-middle"
                />
              </p>
              <p
                v-else-if="entry.summary"
                class="pl-3.5 text-xs text-[#1a1c2c]/60"
              >
                {{ entry.summary }}
              </p>
            </article>
          </div>
        </div>
      </main>

      <!-- 右栏：敌方目标列表 -->
      <aside class="flex min-h-0 flex-col bg-white lg:overflow-y-auto">
        <div class="flex shrink-0 items-center justify-between border-b-2 border-[#1a1c2c] px-4 py-2.5">
          <span class="text-xs font-semibold text-[#1a1c2c]">
            敌方 ({{ aliveEnemies.length }}/{{ enemies.length }})
          </span>
          <span class="text-[11px] text-[#1a1c2c]/45">点击切换目标</span>
        </div>

        <div class="divide-y-2 divide-[#1a1c2c]/20">
          <button
            v-for="enemy in enemies"
            :key="enemy.entity_id"
            type="button"
            :disabled="!enemy.is_alive"
            class="w-full border-l-4 px-4 py-3 text-left"
            :class="
              !enemy.is_alive
                ? 'cursor-default border-l-transparent opacity-45'
                : selectedTarget?.entity_id === enemy.entity_id
                  ? 'border-l-[#ff004d] bg-[#f4f4f4]'
                  : 'border-l-transparent hover:bg-[#f4f4f4]'
            "
            @click="enemy.is_alive && (selectedTargetId = enemy.entity_id)"
          >
            <div class="flex items-center justify-between gap-2">
              <div class="flex min-w-0 items-center gap-1.5">
                <Skull v-if="!enemy.is_alive" class="h-3.5 w-3.5 shrink-0 text-[#1a1c2c]/45" />
                <Crosshair
                  v-else-if="selectedTarget?.entity_id === enemy.entity_id"
                  class="h-3.5 w-3.5 shrink-0 text-[#ff004d]"
                />
                <span class="font-serif-rpg truncate text-sm font-bold text-[#1a1c2c]">
                  {{ enemy.name }}
                </span>
              </div>
              <span
                v-if="!enemy.is_alive"
                class="shrink-0 text-[11px] text-[#1a1c2c]/45"
              >
                已击败
              </span>
            </div>

            <!-- 敌人下回合明牌意图预告（杀戮尖塔式战术决策依据） -->
            <div
              v-if="enemy.is_alive && enemy.next_intent"
              class="mt-2 flex items-center justify-between border-2 border-[#1a1c2c] px-2 py-1 text-[11px] font-bold"
              :class="
                enemy.next_intent.estimated_damage > 0
                  ? 'bg-[#ff004d] text-white'
                  : enemy.next_intent.action_type === 'guard_recover'
                    ? 'bg-[#00e436] text-[#1a1c2c]'
                    : 'bg-[#ffec27] text-[#1a1c2c]'
              "
            >
              <span>意图：{{ enemy.next_intent.label }}</span>
              <span class="font-mono-rpg text-[10.5px]">{{ enemy.next_intent.summary }}</span>
            </div>

            <!-- 敌人血条 + 浮动伤害值 -->
            <div class="mt-2">
              <div class="mb-1 flex items-center justify-between text-[11px]">
                <span class="text-[#1a1c2c]/60">HP</span>
                <div class="font-mono-rpg flex items-center gap-1.5">
                  <span
                    v-if="latestEntityDeltas[enemy.entity_id]?.hp"
                    :key="`e-hp-${enemy.entity_id}-${latestTurn?.id}`"
                    class="animate-delta-pop px-1 font-bold"
                    :class="
                      (latestEntityDeltas[enemy.entity_id]?.hp ?? 0) < 0
                        ? 'bg-[#ff004d] text-white'
                        : 'bg-[#00e436] text-[#1a1c2c]'
                    "
                  >
                    {{
                      (latestEntityDeltas[enemy.entity_id]?.hp ?? 0) > 0
                        ? `+${latestEntityDeltas[enemy.entity_id]?.hp}`
                        : latestEntityDeltas[enemy.entity_id]?.hp
                    }}
                  </span>
                  <span class="font-bold text-[#1a1c2c]">
                    {{ enemy.hp }}<span class="font-normal text-[#1a1c2c]/45">/{{ enemy.max_hp }}</span>
                  </span>
                </div>
              </div>
              <div class="rpg-bar-track h-2 w-full">
                <div
                  class="h-full bg-[#ff004d]"
                  :style="{ width: `${barPercent(enemy.hp, enemy.max_hp)}%` }"
                />
              </div>
            </div>

            <!-- 敌人蓝条（若有） -->
            <div v-if="enemy.max_mp > 0" class="mt-1.5">
              <div class="mb-0.5 flex items-center justify-between text-[10.5px]">
                <span class="text-[#1a1c2c]/45">MP</span>
                <span class="font-mono-rpg text-[#1a1c2c]/60">{{ enemy.mp }}/{{ enemy.max_mp }}</span>
              </div>
              <div class="h-1 w-full bg-[#1a1c2c]/20">
                <div
                  class="h-full bg-[#29adff]"
                  :style="{ width: `${barPercent(enemy.mp, enemy.max_mp)}%` }"
                />
              </div>
            </div>

            <!-- 敌人属性（纯文本行） -->
            <div class="font-mono-rpg mt-2 flex flex-wrap gap-x-3 gap-y-0.5 text-[11px] text-[#1a1c2c]/60">
              <span>力 {{ enemy.effective_attributes.strength }}</span>
              <span>敏 {{ enemy.effective_attributes.dexterity }}</span>
              <span>智 {{ enemy.effective_attributes.intelligence }}</span>
              <span>耐 {{ enemy.effective_attributes.tolerance }}</span>
            </div>

            <!-- 敌人状态效果 -->
            <div v-if="enemy.status_effects.length > 0" class="mt-1.5 flex flex-wrap gap-x-2 gap-y-0.5 text-[11px]">
              <span
                v-for="(ef, idx) in enemy.status_effects"
                :key="`${enemy.entity_id}-ef-${idx}`"
                class="px-1 font-bold"
                :class="isBuffEffect(ef.modifier) ? 'bg-[#00e436] text-[#1a1c2c]' : 'bg-[#ffec27] text-[#1a1c2c]'"
              >
                {{ ef.name }}{{ ef.duration > 0 ? `(${ef.duration}T)` : '' }}
              </span>
            </div>
          </button>
        </div>
      </aside>
    </div>

    <!-- 底部操作区：快捷战术指令 + AI 自由输入栏 -->
    <div class="shrink-0 border-t-4 border-[#1a1c2c] bg-white px-4 py-3">
      <!-- 快捷战术指令行（点击即通过 AI 回合执行，触发骰子动画与战斗叙事） -->
      <div class="mb-3 flex flex-wrap items-center gap-2 text-xs">
        <button
          type="button"
          :disabled="!canAct || !selectedTarget"
          class="inline-flex items-center gap-1 border-2 border-[#1a1c2c] bg-white px-2.5 py-1 font-bold text-[#1a1c2c] shadow-[2px_2px_0_#1a1c2c] hover:bg-[#ff004d] hover:text-white active:translate-x-[2px] active:translate-y-[2px] active:shadow-none disabled:cursor-not-allowed disabled:opacity-50 disabled:shadow-none"
          @click="triggerBasicAttack('strength')"
        >
          <Sword class="h-3.5 w-3.5" />
          力量攻击
          <span class="font-mono-rpg text-[10.5px] opacity-60">
            {{ player.effective_attributes.strength }}
          </span>
        </button>

        <button
          type="button"
          :disabled="!canAct || !selectedTarget"
          class="inline-flex items-center gap-1 border-2 border-[#1a1c2c] bg-white px-2.5 py-1 font-bold text-[#1a1c2c] shadow-[2px_2px_0_#1a1c2c] hover:bg-[#00e436] active:translate-x-[2px] active:translate-y-[2px] active:shadow-none disabled:cursor-not-allowed disabled:opacity-50 disabled:shadow-none"
          @click="triggerBasicAttack('dexterity')"
        >
          <Wind class="h-3.5 w-3.5" />
          敏捷攻击
          <span class="font-mono-rpg text-[10.5px] opacity-60">
            {{ player.effective_attributes.dexterity }}
          </span>
        </button>

        <button
          type="button"
          :disabled="!canAct || !selectedTarget || player.mp < 10"
          class="inline-flex items-center gap-1 border-2 border-[#1a1c2c] bg-white px-2.5 py-1 font-bold text-[#1a1c2c] shadow-[2px_2px_0_#1a1c2c] hover:bg-[#29adff] hover:text-white active:translate-x-[2px] active:translate-y-[2px] active:shadow-none disabled:cursor-not-allowed disabled:opacity-50 disabled:shadow-none"
          @click="triggerBasicAttack('intelligence')"
        >
          <Zap class="h-3.5 w-3.5" />
          法术攻击
          <span class="font-mono-rpg text-[10.5px] opacity-60">10MP</span>
        </button>

        <button
          type="button"
          :disabled="!canAct"
          title="防守架势：本回合受击伤害减半，恢复 +8 MP，降低 5 点压力"
          class="inline-flex items-center gap-1 border-2 border-[#1a1c2c] bg-[#ffec27] px-2.5 py-1 font-bold text-[#1a1c2c] shadow-[2px_2px_0_#1a1c2c] hover:bg-[#00e436] active:translate-x-[2px] active:translate-y-[2px] active:shadow-none disabled:cursor-not-allowed disabled:opacity-50 disabled:shadow-none"
          @click="store.performCombatDefend()"
        >
          <Shield class="h-3.5 w-3.5" />
          防守架势
          <span class="font-mono-rpg text-[10.5px] opacity-75">减伤50%</span>
        </button>

        <!-- 技能快捷按钮（含联动定位、实时连携高亮与冷却提示） -->
        <template v-if="skills.length > 0">
          <span class="mx-1 h-4 w-0.5 bg-[#1a1c2c]/20" />
          <button
            v-for="skill in skills"
            :key="skill.skill_id"
            type="button"
            :disabled="!canCastSkill(skill)"
            :title="`${skill.name}（${ATTR_LABELS[skill.attr_name] ?? skill.attr_name} · ${effectiveSkillMpCost(skill)}MP · 冷却${skill.cooldown ?? 1}回合）\n[${SYNERGY_ROLE_META[skill.synergy_role ?? 'setup'].label}] ${SYNERGY_ROLE_META[skill.synergy_role ?? 'setup'].hint}\n${skill.description}`"
            class="inline-flex items-center gap-1 border-2 border-[#1a1c2c] px-2.5 py-1 font-bold shadow-[2px_2px_0_#1a1c2c] active:translate-x-[2px] active:translate-y-[2px] active:shadow-none disabled:cursor-not-allowed disabled:opacity-50 disabled:shadow-none"
            :class="
              isSkillSynergyReady(skill)
                ? 'bg-[#ffec27] text-[#1a1c2c] hover:bg-[#ff004d] hover:text-white'
                : 'bg-[#29adff] text-white hover:bg-[#1a1c2c]'
            "
            @click="triggerSkill(skill)"
          >
            <Wand2 class="h-3 w-3" />
            <span>{{ skill.name }}</span>
            <span
              v-if="(skill.current_cooldown ?? 0) > 0"
              class="font-mono-rpg bg-[#1a1c2c] px-1 text-[10px] text-[#ffec27]"
            >
              CD:{{ skill.current_cooldown }}
            </span>
            <template v-else>
              <span
                v-if="isSkillSynergyReady(skill)"
                class="bg-[#ff004d] px-1 text-[9.5px] text-white"
              >
                {{ skill.synergy_role === 'detonate' ? '可引爆!' : '连携!' }}
              </span>
              <span class="font-mono-rpg text-[10.5px] opacity-80">
                {{ effectiveSkillMpCost(skill) }}MP
              </span>
            </template>
          </button>
        </template>

        <!-- 消耗品快捷按钮（每回合限 1 次快速动作，不消耗主行动） -->
        <template v-if="consumables.length > 0">
          <span class="mx-1 h-4 w-0.5 bg-[#1a1c2c]/20" />
          <span class="font-mono-rpg text-[10px] font-bold text-[#1a1c2c]/60">
            {{ player.combat_item_used_this_turn ? '快速道具(0/1)' : '快速道具(1/1)' }}
          </span>
          <button
            v-for="placed in consumables"
            :key="placed.item.item_id"
            type="button"
            :disabled="!canAct || Boolean(player.combat_item_used_this_turn)"
            :title="
              player.combat_item_used_this_turn
                ? '本回合已使用过快速道具，请先执行主行动'
                : `${placed.item.description}（快速动作，不结束回合）`
            "
            class="inline-flex items-center gap-1 border-2 border-[#1a1c2c] bg-[#00e436] px-2.5 py-1 font-bold text-[#1a1c2c] shadow-[2px_2px_0_#1a1c2c] hover:bg-[#ffec27] active:translate-x-[2px] active:translate-y-[2px] active:shadow-none disabled:cursor-not-allowed disabled:opacity-50 disabled:shadow-none"
            @click="triggerItem(placed)"
          >
            <FlaskConical class="h-3 w-3" />
            {{ placed.item.name }}
            <span v-if="(placed.item.heal_hp ?? 0) > 0" class="font-mono-rpg text-[10.5px]">
              +{{ placed.item.heal_hp }}HP
            </span>
            <span v-if="(placed.item.heal_mp ?? 0) > 0" class="font-mono-rpg text-[10.5px]">
              +{{ placed.item.heal_mp }}MP
            </span>
          </button>
        </template>
      </div>

      <!-- AI 自由战斗行动输入框 -->
      <form class="flex gap-3" @submit.prevent="submitFreeAction">
        <input
          v-model="actionInput"
          type="text"
          :disabled="!canAct"
          :placeholder="
            selectedTarget
              ? `输入对「${selectedTarget.name}」的战斗行动，或任意战术动作...`
              : '输入战斗行动...'
          "
          class="crpg-input flex-1 px-3 py-2 text-sm disabled:opacity-50"
        />
        <button
          type="submit"
          :disabled="!canAct || !actionInput.trim()"
          class="crpg-btn-brass inline-flex shrink-0 items-center gap-1.5 px-4 py-2 text-xs"
        >
          <Send class="h-3.5 w-3.5" />
          发送
        </button>
      </form>
    </div>
  </section>
</template>

<style scoped>
@keyframes delta-pop {
  0% {
    transform: translateY(4px);
    opacity: 0;
  }
  100% {
    transform: translateY(0);
    opacity: 1;
  }
}

.animate-delta-pop {
  animation: delta-pop 0.22s steps(2, end) both;
}
</style>
