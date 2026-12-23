<script setup lang="ts">
import {
  BookOpen,
  Feather,
  Loader2,
  RefreshCw,
  RotateCcw,
  Send,
  Skull,
  Swords,
  Trophy,
} from 'lucide-vue-next'
import { computed, nextTick, ref, watch } from 'vue'
import { useGameStore } from '../stores/gameStore'
import { ATTR_LABELS, EVENT_TYPE_META, type EventChoice } from '../types/game'
import { formatMods } from '../utils/gameFormat'
import DiceRollStage from './DiceRollStage.vue'
import PixelIcon from './PixelIcon.vue'
import RollAndDiffPanel from './RollAndDiffPanel.vue'

const emit = defineEmits<{
  openSettlement: []
}>()

const store = useGameStore()
const inputText = ref('')
const scrollRef = ref<HTMLElement | null>(null)

// 像素风事件类型徽章（实色填充）
const EVENT_PIXEL_BADGE: Record<string, string> = {
  rest: 'bg-[#00e436] text-[#1a1c2c]',
  encounter: 'bg-[#ffec27] text-[#1a1c2c]',
  combat: 'bg-[#ff004d] text-white',
  shop: 'bg-[#29adff] text-[#1a1c2c]',
  treasure: 'bg-[#ffec27] text-[#1a1c2c]',
}
const isDead = computed(() => store.isDefeat)
const isVictory = computed(() => store.isVictory)
const isEnded = computed(() => store.isGameEnded)
const currentNode = computed(() => store.snapshot?.current_node ?? null)
const activeEvent = computed(() => currentNode.value?.active_event ?? null)
const pendingScenario = computed(() => store.pendingScenarioEvent)
const scenarioQuests = computed(() => store.scenarioQuests)
const playerSupplies = computed(() => store.snapshot?.player?.supplies ?? 0)
const playerGold = computed(() => store.snapshot?.player?.gold ?? 0)
const upgradableSkills = computed(() =>
  (store.snapshot?.player?.skills ?? []).filter((s) => !s.name.endsWith('+')),
)
const townServicesLeft = computed(() => {
  if (!currentNode.value) return 0
  const limit = currentNode.value.town_services_limit ?? 2
  const used = currentNode.value.town_services_used ?? 0
  return Math.max(0, limit - used)
})

function canPickChoice(choice: EventChoice): boolean {
  if (store.isStreaming || store.isCombatActing || isEnded.value) return false
  if (choice.choice_type === 'cost' && playerSupplies.value < choice.supply_cost) return false
  return true
}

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
  <!-- 右侧贴边全高对话与叙事长栏（像素风白底面板） -->
  <section class="flex h-full min-h-0 flex-col bg-white">
    <!-- 顶部栏 + 固定当前节点随机事件横幅 -->
    <div class="shrink-0 border-b-2 border-[#1a1c2c] bg-[#f4f4f4]">
      <div class="flex items-center justify-between px-4 py-2">
        <div class="flex items-center gap-2">
          <BookOpen class="h-3.5 w-3.5 text-[#ff004d]" />
          <span class="font-serif-rpg text-xs font-bold tracking-[0.12em] text-[#1a1c2c]">
            事件记录
          </span>
        </div>

        <span
          v-if="store.isStreaming"
          class="inline-flex items-center gap-1.5 text-[11px] font-bold text-[#ff004d]"
        >
          <Loader2 class="pixel-blink h-3 w-3 text-[#ff004d]" />
          处理中...
        </span>
        <span v-else class="font-mono-rpg text-[10.5px] text-[#1a1c2c]/60">
          {{ store.feed.length }} 条记录
        </span>
      </div>

      <!-- V0.2 任务进度条（仅自定义规则世界展示） -->
      <div
        v-if="scenarioQuests.length > 0"
        class="border-t-2 border-[#1a1c2c]/20 bg-white px-4 py-1.5"
      >
        <div class="flex flex-wrap items-center gap-1.5 text-[10.5px]">
          <span class="font-bold text-[#1a1c2c]/60">任务:</span>
          <span
            v-for="q in scenarioQuests"
            :key="q.id"
            class="border border-[#1a1c2c] px-1.5 py-0.5 font-bold"
            :class="
              q.status === 'completed'
                ? 'bg-[#00e436] text-[#1a1c2c]'
                : q.status === 'missed'
                  ? 'bg-[#c2c3c7] text-[#1a1c2c]/70 line-through'
                  : 'bg-[#ffec27]/60 text-[#1a1c2c]'
            "
            :title="q.description || q.title"
          >
            {{ q.title }}
          </span>
        </div>
      </div>

      <!-- V0.2 声明式剧情事件 / 终局抉择卡片（阻塞移动直至选择完成） -->
      <div
        v-if="pendingScenario && !isEnded"
        class="border-t-2 border-[#1a1c2c] px-4 py-2.5"
        :class="pendingScenario.is_ending ? 'bg-[#ffec27]/35' : 'bg-[#29adff]/15'"
      >
        <div class="flex items-center justify-between gap-2">
          <span class="font-serif-rpg text-xs font-bold text-[#1a1c2c]">
            {{ pendingScenario.is_ending ? '终局抉择' : '剧情事件' }} · {{ pendingScenario.title }}
          </span>
          <span
            class="border border-[#1a1c2c] px-1.5 py-0.5 text-[10px] font-bold"
            :class="pendingScenario.is_ending ? 'bg-[#ffec27] text-[#1a1c2c]' : 'bg-[#29adff] text-white'"
          >
            必选
          </span>
        </div>
        <p v-if="pendingScenario.description" class="mt-1 text-[11px] leading-relaxed text-[#1a1c2c]/80">
          {{ pendingScenario.description }}
        </p>
        <div class="mt-2 flex flex-wrap gap-2">
          <button
            v-for="ch in pendingScenario.choices"
            :key="ch.id"
            type="button"
            :disabled="store.isCombatActing || store.isStreaming"
            class="crpg-btn-brass px-3 py-1 text-[11px] disabled:opacity-40"
            :title="ch.description || ch.label"
            @click="store.chooseScenarioOption(pendingScenario.event_id, ch.id)"
          >
            {{ ch.label }}
          </button>
        </div>
      </div>

      <!-- 常驻当前节点随机事件提示栏 -->
      <div
        v-if="activeEvent && currentNode"
        class="border-t-2 border-[#1a1c2c]/20 bg-[#f4f4f4] px-4 py-2"
      >
        <div class="flex items-center justify-between gap-2">
          <div class="flex min-w-0 items-center gap-1.5">
            <span
              class="shrink-0 border-2 border-[#1a1c2c] px-1.5 py-0.5 text-[10px] font-bold"
              :class="
                currentNode.event_resolved
                  ? 'bg-white text-[#1a1c2c]/60'
                  : EVENT_PIXEL_BADGE[activeEvent.event_type] ?? 'bg-[#1a1c2c] text-white'
              "
            >
              {{ EVENT_TYPE_META[activeEvent.event_type].label }}
            </span>
            <span class="font-serif-rpg truncate text-xs font-bold text-[#1a1c2c]">
              {{ activeEvent.title }}
            </span>
          </div>
          <span
            class="shrink-0 px-1 text-[10.5px] font-bold"
            :class="currentNode.event_resolved ? 'bg-[#00e436] text-[#1a1c2c]' : 'bg-[#ffec27] text-[#1a1c2c]'"
          >
            {{ currentNode.event_resolved ? '已结束 · 可离开' : '进行中' }}
          </span>
        </div>
        <p class="mt-1 line-clamp-2 text-[11.5px] leading-relaxed text-[#1a1c2c]/60">
          {{ activeEvent.description }}
        </p>

        <!-- 结构化事件方案选择（每个方案有明确属性/代价与后果，执行后推进事件，不可无限重掷） -->
        <div
          v-if="
            !currentNode.event_resolved &&
            activeEvent.event_type === 'encounter' &&
            (activeEvent.choices?.length ?? 0) > 0
          "
          class="mt-2.5 space-y-1.5 border-t border-[#1a1c2c]/15 pt-2"
        >
          <button
            v-for="ch in activeEvent.choices"
            :key="ch.choice_id"
            type="button"
            :disabled="!canPickChoice(ch)"
            class="w-full border-2 border-[#1a1c2c] bg-white px-2.5 py-2 text-left transition hover:bg-[#ffec27]/25 disabled:cursor-not-allowed disabled:opacity-45"
            @click="store.chooseEventOption(ch.choice_id)"
          >
            <div class="flex items-center justify-between gap-2 text-xs">
              <span class="font-bold text-[#1a1c2c]">{{ ch.label }}</span>
              <span class="font-mono-rpg shrink-0 text-[10.5px] font-bold text-[#1a1c2c]/75">
                <template v-if="ch.choice_type === 'check' && ch.attr_name">
                  {{ ATTR_LABELS[ch.attr_name] ?? ch.attr_name }} · 难度 +{{
                    Math.max(0, currentNode.difficulty + ch.difficulty_mod)
                  }}
                </template>
                <template v-else-if="ch.choice_type === 'cost'">
                  消耗 {{ ch.supply_cost }} 补给
                </template>
                <template v-else>
                  免检定
                </template>
              </span>
            </div>
            <div class="mt-0.5 flex flex-wrap gap-x-2.5 text-[10.5px] leading-snug">
              <span v-if="ch.success_preview" class="text-[#1a1c2c]/80">
                成: {{ ch.success_preview }}
              </span>
              <span v-if="ch.failure_preview" class="text-[#ff004d]">
                败: {{ ch.failure_preview }}
              </span>
            </div>
          </button>
        </div>

        <!-- 城镇有限整备操作栏（休整 / 补给 / 减压 / 结束整备） -->
        <div
          v-else-if="!currentNode.event_resolved && activeEvent.event_type === 'rest'"
          class="mt-2.5 space-y-1.5 border-t border-[#1a1c2c]/15 pt-2"
        >
          <div class="flex items-center justify-between text-[10.5px] font-bold text-[#1a1c2c]/70">
            <span>城镇整备（剩余 {{ townServicesLeft }}/{{ currentNode.town_services_limit ?? 2 }} 次）</span>
            <button
              type="button"
              :disabled="store.isStreaming || store.isCombatActing || isEnded"
              class="underline hover:text-[#1a1c2c] disabled:opacity-40"
              @click="store.runTownAction('leave_town')"
            >
              结束整备启程
            </button>
          </div>
          <div class="grid grid-cols-3 gap-1.5">
            <button
              type="button"
              :disabled="store.isStreaming || store.isCombatActing || isEnded || townServicesLeft <= 0"
              class="border-2 border-[#1a1c2c] bg-white px-2 py-1.5 text-left text-[11px] transition hover:bg-[#00e436]/25 disabled:opacity-40"
              @click="store.runTownAction('camp_rest')"
            >
              <div class="font-bold text-[#1a1c2c]">营地休整</div>
              <div class="text-[10px] text-[#1a1c2c]/65">+60%血蓝 -25压</div>
            </button>
            <button
              type="button"
              :disabled="store.isStreaming || store.isCombatActing || isEnded || townServicesLeft <= 0"
              class="border-2 border-[#1a1c2c] bg-white px-2 py-1.5 text-left text-[11px] transition hover:bg-[#ffec27]/30 disabled:opacity-40"
              @click="store.runTownAction('resupply')"
            >
              <div class="font-bold text-[#1a1c2c]">补充补给</div>
              <div class="text-[10px] text-[#1a1c2c]/65">+4 远征补给</div>
            </button>
            <button
              type="button"
              :disabled="store.isStreaming || store.isCombatActing || isEnded || townServicesLeft <= 0"
              class="border-2 border-[#1a1c2c] bg-white px-2 py-1.5 text-left text-[11px] transition hover:bg-[#29adff]/25 disabled:opacity-40"
              @click="store.runTownAction('calm_mind')"
            >
              <div class="font-bold text-[#1a1c2c]">静心减压</div>
              <div class="text-[10px] text-[#1a1c2c]/65">-40压力 +30%蓝</div>
            </button>
          </div>
          <!-- 营火磨砺战技（强化 1 个已习得技能） -->
          <div
            v-if="upgradableSkills.length > 0 && townServicesLeft > 0"
            class="flex flex-wrap items-center gap-1.5 pt-1"
          >
            <span class="text-[10px] font-bold text-[#ff004d]">磨砺战技：</span>
            <button
              v-for="sk in upgradableSkills"
              :key="`upg-${sk.skill_id}`"
              type="button"
              :disabled="store.isStreaming || store.isCombatActing || isEnded"
              class="border-2 border-[#1a1c2c] bg-[#ffec27] px-2 py-0.5 text-[10.5px] font-bold text-[#1a1c2c] hover:bg-[#ff004d] hover:text-white disabled:opacity-40"
              @click="store.runTownAction('upgrade_skill', sk.skill_id)"
            >
              强化「{{ sk.name }}」
            </button>
          </div>
        </div>

        <!-- 行商补给站（零延迟金币消费界面） -->
        <div
          v-else-if="!currentNode.event_resolved && activeEvent.event_type === 'shop'"
          class="mt-2.5 space-y-2 border-t border-[#1a1c2c]/15 pt-2"
        >
          <div class="flex items-center justify-between text-[11px] font-bold">
            <span class="text-[#1a1c2c]">当前持有金币：<strong class="font-mono-rpg text-[#ff004d]">{{ playerGold }}</strong></span>
            <button
              type="button"
              :disabled="store.isStreaming || store.isCombatActing || isEnded"
              class="border-2 border-[#1a1c2c] bg-white px-2 py-0.5 text-[10.5px] font-bold text-[#1a1c2c] hover:bg-[#29adff] hover:text-white disabled:opacity-40"
              @click="store.leaveShopNode()"
            >
              离开行商启程
            </button>
          </div>
          <div class="space-y-1.5">
            <div
              v-for="offer in activeEvent.shop_offers ?? []"
              :key="offer.offer_id"
              class="flex items-center justify-between gap-2 border-2 border-[#1a1c2c] bg-white px-2.5 py-1.5 text-xs"
              :class="offer.purchased ? 'opacity-45' : ''"
            >
              <div class="min-w-0 flex-1">
                <div class="flex items-center gap-1.5 font-bold text-[#1a1c2c]">
                  <PixelIcon v-if="offer.item?.icon" :icon="offer.item.icon" :size="18" />
                  <span class="truncate">{{ offer.label }}</span>
                </div>
                <div class="truncate text-[10px] text-[#1a1c2c]/65">
                  {{ offer.item && Object.keys(offer.item.modifiers || {}).length ? formatMods(offer.item.modifiers) : offer.description }}
                </div>
              </div>
              <button
                type="button"
                :disabled="offer.purchased || playerGold < offer.price || store.isStreaming || store.isCombatActing || isEnded"
                class="font-mono-rpg shrink-0 border-2 border-[#1a1c2c] px-2.5 py-1 text-[10.5px] font-bold disabled:opacity-40"
                :class="
                  offer.purchased
                    ? 'bg-[#f4f4f4] text-[#1a1c2c]/50'
                    : 'bg-[#ffec27] text-[#1a1c2c] hover:bg-[#00e436]'
                "
                @click="store.buyShopItem(offer.offer_id)"
              >
                {{ offer.purchased ? '已售罄' : `${offer.price} 金` }}
              </button>
            </div>
          </div>
        </div>

        <!-- 遗物宝箱（得偿所愿：3 选 1 异形道具或折换金币补给） -->
        <div
          v-else-if="!currentNode.event_resolved && activeEvent.event_type === 'treasure'"
          class="mt-2.5 space-y-2 border-t border-[#1a1c2c]/15 pt-2"
        >
          <div class="flex items-center justify-between text-[11px] font-bold">
            <span class="text-[#1a1c2c]">挑选 1 件遗物带走：</span>
            <button
              type="button"
              :disabled="store.isStreaming || store.isCombatActing || isEnded"
              class="underline text-[#1a1c2c]/70 hover:text-[#ff004d] disabled:opacity-40"
              @click="store.pickTreasureItem(null)"
            >
              放弃折换（+45金/+2粮）
            </button>
          </div>
          <div class="space-y-1.5">
            <button
              v-for="tr in activeEvent.treasure_choices ?? []"
              :key="tr.item_id"
              type="button"
              :disabled="store.isStreaming || store.isCombatActing || isEnded"
              class="flex w-full items-center gap-2.5 border-2 border-[#1a1c2c] bg-white px-2.5 py-2 text-left text-xs shadow-[2px_2px_0_#1a1c2c] hover:bg-[#ffec27]/50 disabled:opacity-40"
              @click="store.pickTreasureItem(tr.item_id)"
            >
              <PixelIcon v-if="tr.icon" :icon="tr.icon" :size="24" />
              <div class="min-w-0 flex-1">
                <div class="font-bold text-[#1a1c2c]">{{ tr.name }}</div>
                <div class="text-[10.5px] font-bold text-[#ff004d]">
                  {{ Object.keys(tr.modifiers || {}).length ? formatMods(tr.modifiers) : tr.description }}
                </div>
              </div>
              <span class="shrink-0 text-[10.5px] font-bold text-[#1a1c2c]">拾取 →</span>
            </button>
          </div>
        </div>
      </div>
    </div>

    <!-- 中部纵向叙事对话流 -->
    <div ref="scrollRef" class="min-h-0 flex-1 overflow-y-auto px-5 py-5">
      <div class="space-y-5">
        <article v-for="(item, idx) in store.feed" :key="item.id">
          <!-- 系统章节分隔线 -->
          <div
            v-if="item.role === 'system'"
            class="flex items-center gap-2.5 py-1 text-center text-[11px] text-[#1a1c2c]/60"
          >
            <span class="h-[2px] flex-1 bg-[#1a1c2c]/20" />
            <span class="font-serif-rpg shrink-0 text-[#1a1c2c]/60">{{ item.text }}</span>
            <span class="h-[2px] flex-1 bg-[#1a1c2c]/20" />
          </div>

          <!-- 独立战斗最简一行记录 -->
          <div
            v-else-if="item.role === 'combat'"
            class="flex items-start justify-between gap-2 border-l-4 border-[#ff004d] bg-[#f4f4f4] px-2.5 py-1.5 text-[11.5px] text-[#1a1c2c]"
          >
            <span class="flex min-w-0 items-start gap-1.5 leading-snug">
              <Swords class="mt-0.5 h-3 w-3 shrink-0 text-[#ff004d]" />
              <span class="break-words">{{ item.text }}</span>
            </span>
            <span class="font-mono-rpg shrink-0 text-[10px] text-[#1a1c2c]/45">
              {{ item.timestamp }}
            </span>
          </div>

          <!-- 玩家抉择块 -->
          <div
            v-else-if="item.role === 'player'"
            class="border-l-4 border-[#ff004d] bg-[#f4f4f4] px-3.5 py-2"
          >
            <div class="flex items-center justify-between text-[10.5px]">
              <span class="font-bold text-[#ff004d]">你</span>
              <span class="font-mono-rpg text-[#1a1c2c]/45">{{ item.timestamp }}</span>
            </div>
            <p class="font-serif-rpg mt-0.5 text-[14.5px] font-semibold text-[#1a1c2c]">
              {{ item.text }}
            </p>
          </div>

          <!-- DM 叙事正文 + 检定与状态变化 -->
          <div v-else class="space-y-2">
            <div
              v-if="item.fallbackReason === 'model_error'"
              class="border-2 border-[#ff004d] bg-white px-2.5 py-1 text-[11px] font-bold text-[#ff004d]"
            >
              响应失败，本回合未执行角色动作
            </div>

            <!-- 最新一条 DM 记录使用骰子判定动画台，历史记录使用静态明细 -->
            <div
              v-if="
                idx === store.feed.length - 1 &&
                (item.streaming || (item.rolls && item.rolls.length > 0))
              "
              class="border-2 border-[#1a1c2c] bg-white"
            >
              <DiceRollStage
                :rolls="item.rolls ?? []"
                :state-changes="item.stateChanges ?? []"
                :rule-error="item.ruleError"
                :turn-key="item.id"
                :is-pending="item.streaming"
              />
            </div>
            <RollAndDiffPanel
              v-else
              :rolls="item.rolls"
              :state-changes="item.stateChanges"
              :rule-error="item.ruleError"
            />

            <p
              class="font-serif-rpg whitespace-pre-wrap text-[15px] leading-[1.88] tracking-[0.015em] text-[#1a1c2c]"
            >
              {{ item.text }}
              <span
                v-if="item.streaming"
                class="pixel-blink ml-1 inline-block h-4 w-1.5 bg-[#ff004d] align-middle"
              />
            </p>

            <!-- 高危续步确认 -->
            <div
              v-if="item.pendingConfirmation && !item.streaming"
              class="mt-1.5 border-2 border-[#1a1c2c] bg-[#ffec27] p-2.5 text-xs text-[#1a1c2c]"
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
                  继续：{{ item.pendingConfirmation.suggested_input }}
                </button>
                <button
                  type="button"
                  class="crpg-btn-ghost px-2.5 py-1 text-[11px]"
                  @click="item.pendingConfirmation = null"
                >
                  取消
                </button>
              </div>
            </div>
          </div>
        </article>
      </div>
    </div>

    <!-- 底部：终局横幅（阵亡/通关）或 编号行动选项 + 输入框 -->
    <div class="shrink-0 border-t-4 border-[#1a1c2c] bg-[#f4f4f4] px-4 py-3">
      <div
        v-if="isEnded && !store.isStreaming"
        class="flex flex-wrap items-center justify-between gap-2.5 border-2 px-3.5 py-2.5"
        :class="
          isVictory
            ? 'border-[#1a1c2c] bg-[#ffec27]'
            : 'border-[#ff004d] bg-white'
        "
      >
        <div
          class="flex items-center gap-2 text-xs font-bold"
          :class="isVictory ? 'text-[#1a1c2c]' : 'text-[#ff004d]'"
        >
          <Trophy v-if="isVictory" class="h-4 w-4 text-[#1a1c2c]" />
          <Skull v-else class="h-4 w-4 text-[#ff004d]" />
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
            <span class="flex items-center gap-1 text-[11px] text-[#1a1c2c]/60">
              <Feather class="h-3 w-3 text-[#ff004d]" />
              参考行动
            </span>
            <button
              type="button"
              title="换一批"
              :disabled="store.isStreaming || store.isLoadingSuggestions"
              class="inline-flex items-center gap-1 text-[11px] font-bold text-[#1a1c2c]/60 hover:text-[#ff004d] disabled:opacity-40"
              @click="store.refreshSuggestions()"
            >
              <RefreshCw
                class="h-3 w-3"
                :class="store.isLoadingSuggestions ? 'pixel-blink text-[#ff004d]' : ''"
              />
              换一批
            </button>
          </div>

          <div
            v-if="store.isLoadingSuggestions && store.suggestions.length === 0"
            class="pixel-blink py-1 text-xs text-[#1a1c2c]/45"
          >
            生成中...
          </div>

          <div v-else-if="store.suggestions.length > 0" class="space-y-1">
            <button
              v-for="(hint, idx) in store.suggestions"
              :key="hint"
              type="button"
              :disabled="store.isStreaming || store.isCombatActing"
              class="group flex w-full items-baseline gap-2 border-2 border-[#1a1c2c]/20 bg-white px-2.5 py-1.5 text-left text-xs text-[#1a1c2c] hover:border-[#1a1c2c] hover:bg-[#29adff] hover:text-white disabled:opacity-40"
              @click="useHint(hint)"
            >
              <span class="font-mono-rpg font-bold text-[#ff004d] group-hover:text-white">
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
            :disabled="store.isStreaming || store.isCombatActing"
            placeholder="输入你的行动..."
            class="crpg-input flex-1 px-3 py-2 text-sm disabled:opacity-50"
          />
          <button
            type="submit"
            :disabled="store.isStreaming || store.isCombatActing || !inputText.trim()"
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
