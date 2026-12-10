<script setup lang="ts">
import {
  Backpack,
  Dices,
  Flame,
  Heart,
  ScrollText,
  Sparkles,
  User,
  Wand2,
  X,
} from 'lucide-vue-next'
import { computed, ref } from 'vue'
import { useGameStore } from '../stores/gameStore'
import { ATTR_LABELS, type AttrKey, type Skill } from '../types/game'
import TarkovInventory from './TarkovInventory.vue'

const store = useGameStore()
const player = computed(() => store.snapshot?.player ?? null)
const world = computed(() => store.snapshot?.world ?? null)

// 窄屏 (< xl) 下在底部操作坞内切换属性 / 物品栏；宽屏 (>= xl) 同屏双栏直出
const mobileTab = ref<'stats' | 'inventory'>('stats')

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

const itemCount = computed(() => player.value?.inventory?.items.length ?? 0)
const skills = computed(() => player.value?.skills ?? [])
const pendingSkills = computed(() => player.value?.pending_skills ?? [])
const inCombat = computed(() => {
  const node = store.snapshot?.current_node
  const aliveEnemies = (store.snapshot?.node_enemies ?? []).some((e) => e.is_alive)
  return (
    node?.active_event?.event_type === 'combat' &&
    !node.event_resolved &&
    aliveEnemies
  )
})
const isGameEnded = computed(
  () =>
    store.snapshot?.game_status === 'victory' ||
    store.snapshot?.game_status === 'defeat' ||
    player.value?.is_alive === false,
)

function canCastSkill(skill: Skill): boolean {
  if (!player.value || store.isStreaming || isGameEnded.value) return false
  if (player.value.mp < skill.mp_cost) return false
  if (skill.target_type === 'enemy' && !inCombat.value) return false
  return true
}

function triggerSkill(skill: Skill) {
  if (!canCastSkill(skill)) return
  void store.sendAction(`释放技能「${skill.name}」`)
}

function attrDelta(key: AttrKey): number {
  if (!player.value) return 0
  return player.value.effective_attributes[key] - player.value.attributes[key]
}

function isBuffEffect(modifier: Record<string, number>): boolean {
  const vals = Object.values(modifier)
  return vals.length > 0 && vals.every((v) => v >= 0) && vals.some((v) => v > 0)
}
</script>

<template>
  <!-- 底部《暗黑地牢》式常驻角色与塔科夫背包操作坞 -->
  <aside
    v-if="player"
    class="bg-gradient-to-b from-[#161411] to-[#100e0c] shadow-[0_-8px_24px_rgba(0,0,0,0.6)]"
  >
    <!-- 窄屏页签切换条（xl 以上自动隐藏，左右双栏同时展开） -->
    <div class="flex border-b border-[#e2ceae]/12 bg-[#0d0c0a] px-3 xl:hidden">
      <button
        type="button"
        class="relative flex items-center gap-1.5 px-3 py-2 text-xs font-medium"
        :class="mobileTab === 'stats' ? 'text-[#f2e5cb]' : 'text-[#857b6e]'"
        @click="mobileTab = 'stats'"
      >
        <ScrollText class="h-3.5 w-3.5 text-[#c8a05a]" />
        角色属性
        <span
          v-if="mobileTab === 'stats'"
          class="absolute inset-x-2 bottom-0 h-[2px] bg-[#c8a05a]"
        />
      </button>
      <button
        type="button"
        class="relative flex items-center gap-1.5 px-3 py-2 text-xs font-medium"
        :class="mobileTab === 'inventory' ? 'text-[#f2e5cb]' : 'text-[#857b6e]'"
        @click="mobileTab = 'inventory'"
      >
        <Backpack class="h-3.5 w-3.5 text-[#c8a05a]" />
        物品栏 ({{ itemCount }})
        <span
          v-if="mobileTab === 'inventory'"
          class="absolute inset-x-2 bottom-0 h-[2px] bg-[#c8a05a]"
        />
      </button>
    </div>

    <div class="grid grid-cols-1 xl:grid-cols-[minmax(320px,1fr)_auto]">
      <!-- 左侧区：角色头像、刻度血蓝条、六维属性铭牌与状态效果 -->
      <div
        class="flex flex-col justify-between gap-3 p-3.5 xl:border-r xl:border-[#e2ceae]/12"
        :class="mobileTab === 'stats' ? 'flex' : 'hidden xl:flex'"
      >
        <!-- 头像 + 名称 + 分段刻度血蓝槽 -->
        <div class="flex flex-wrap items-center gap-3.5">
          <div class="flex items-center gap-2.5">
            <div
              class="flex h-12 w-12 shrink-0 items-center justify-center border border-[#c8a05a]/55 bg-[#1e1810] text-[#ebcd91] shadow-[inset_0_2px_8px_rgba(0,0,0,0.75)]"
            >
              <User class="h-6 w-6" />
            </div>
            <div>
              <div class="flex items-center gap-2">
                <h2 class="font-serif-rpg text-base font-bold text-[#f2e7d3]">
                  {{ player.name }}
                </h2>
                <span
                  class="border px-1.5 py-0.5 text-[10px] font-semibold"
                  :class="
                    player.is_alive
                      ? 'border-[#4e8f6d]/45 bg-[#16271e] text-[#98d8b7]'
                      : 'border-[#c2414b]/55 bg-[#2a1316] text-[#f3a8ae]'
                  "
                >
                  {{ player.is_alive ? '存活' : '已阵亡' }}
                </span>
              </div>
              <div class="font-mono-rpg mt-0.5 text-[10.5px] text-[#857b6e]">
                探索 #{{ world?.action_count ?? 0 }} · v{{ world?.version ?? 0 }}
              </div>
            </div>
          </div>

          <!-- 刻度血条与蓝条 -->
          <div class="grid min-w-[210px] flex-1 grid-cols-2 gap-3">
            <div>
              <div class="mb-1 flex items-center justify-between text-[11px]">
                <span class="flex items-center gap-1 font-semibold text-[#e89ea4]">
                  <Heart class="h-3 w-3 fill-[#b8323c]/50 text-[#e35d67]" />
                  生命
                </span>
                <span class="font-mono-rpg font-bold text-[#f2e7d3]">
                  {{ player.hp }}<span class="font-normal text-[#7c7265]">/{{ player.max_hp }}</span>
                </span>
              </div>
              <div class="rpg-bar-track h-3 w-full overflow-hidden">
                <div
                  class="h-full bg-gradient-to-r from-[#821b23] via-[#bd343e] to-[#e6626c] transition-all duration-400"
                  :style="{ width: `${hpPercent}%` }"
                />
              </div>
            </div>

            <div>
              <div class="mb-1 flex items-center justify-between text-[11px]">
                <span class="flex items-center gap-1 font-semibold text-[#9ec7ec]">
                  <Sparkles class="h-3 w-3 text-[#64a7e3]" />
                  魔力
                </span>
                <span class="font-mono-rpg font-bold text-[#f2e7d3]">
                  {{ player.mp }}<span class="font-normal text-[#7c7265]">/{{ player.max_mp }}</span>
                </span>
              </div>
              <div class="rpg-bar-track h-3 w-full overflow-hidden">
                <div
                  class="h-full bg-gradient-to-r from-[#1c446b] via-[#2f699e] to-[#64a7e3] transition-all duration-400"
                  :style="{ width: `${mpPercent}%` }"
                />
              </div>
            </div>
          </div>
        </div>

        <!-- 6 维属性紧凑铭牌矩阵 -->
        <div class="grid grid-cols-3 gap-1.5 sm:grid-cols-6">
          <div
            v-for="key in attrKeys"
            :key="key"
            class="crpg-inset flex flex-col justify-between px-2.5 py-1.5 transition hover:border-[#c8a05a]/40"
          >
            <div class="flex items-center justify-between text-[10.5px] text-[#988e7f]">
              <span>{{ ATTR_LABELS[key] }}</span>
              <span
                v-if="attrDelta(key) !== 0"
                class="font-mono-rpg text-[10px] font-bold"
                :class="attrDelta(key) < 0 ? 'text-[#e35d67]' : 'text-[#76c89f]'"
              >
                {{ attrDelta(key) > 0 ? `+${attrDelta(key)}` : attrDelta(key) }}
              </span>
            </div>
            <div class="font-mono-rpg mt-0.5 flex items-baseline gap-1">
              <span
                class="text-base font-bold leading-none"
                :class="
                  attrDelta(key) < 0
                    ? 'text-[#f0a3a9]'
                    : attrDelta(key) > 0
                      ? 'text-[#9ee0be]'
                      : 'text-[#f2e5cb]'
                "
              >
                {{ player.effective_attributes[key] }}
              </span>
              <span class="text-[9.5px] text-[#665d52]">/{{ player.attributes[key] }}</span>
            </div>
          </div>
        </div>

        <!-- 技能快捷栏（上限 4 个，由 LLM 动态生成，消耗 MP） -->
        <div class="border-t border-[#e2ceae]/10 pt-2">
          <div class="mb-1.5 flex items-center justify-between text-[10.5px] text-[#8d8273]">
            <span class="flex items-center gap-1 font-medium text-[#9ec7ec]">
              <Wand2 class="h-3 w-3 text-[#64a7e3]" />
              技能栏 ({{ skills.length }}/4)
            </span>
            <span class="text-[10px] text-[#6d6358]">点击快捷释放（消耗 MP）</span>
          </div>
          <div class="grid grid-cols-2 gap-1.5 sm:grid-cols-4">
            <button
              v-for="skill in skills"
              :key="skill.skill_id"
              type="button"
              :disabled="!canCastSkill(skill)"
              :title="`${skill.name}（${ATTR_LABELS[skill.attr_name] ?? skill.attr_name} · ${skill.mp_cost} MP）\n${skill.description}`"
              class="flex flex-col items-start border px-2 py-1.5 text-left transition"
              :class="
                canCastSkill(skill)
                  ? 'border-[#4d82b3]/55 bg-[#121d28] text-[#e1effc] hover:border-[#64a7e3] hover:bg-[#192938]'
                  : 'cursor-not-allowed border-[#e2ceae]/10 bg-[#12100e] text-[#6b6257] opacity-65'
              "
              @click="triggerSkill(skill)"
            >
              <div class="flex w-full items-center justify-between gap-1">
                <span class="truncate text-[11px] font-semibold">{{ skill.name }}</span>
                <span class="font-mono-rpg shrink-0 text-[10px] text-[#7db8eb]">
                  {{ skill.mp_cost }}MP
                </span>
              </div>
              <span class="mt-0.5 truncate text-[9.5px] text-[#8f9baa]">
                {{ ATTR_LABELS[skill.attr_name] ?? skill.attr_name }} ·
                {{ skill.target_type === 'self' ? '自身' : '敌方' }}
              </span>
            </button>
          </div>

          <!-- 技能栏满 4 个时的新技能领悟替换条 -->
          <div
            v-if="pendingSkills.length > 0"
            class="mt-2 border border-[#c8a05a]/50 bg-[#1e1810] p-2 text-[11px] text-[#f2e2be]"
          >
            <div class="flex items-center justify-between gap-2">
              <span>
                领悟新技能
                <strong class="text-[#f5dfb2]">【{{ pendingSkills[0].name }}】</strong>
                <span class="font-mono-rpg text-[10px] text-[#9ec7ec]">
                  ({{ pendingSkills[0].mp_cost }} MP)
                </span>
                — 技能栏已满，选择要替换的旧技能：
              </span>
              <button
                type="button"
                class="inline-flex items-center gap-0.5 text-[10px] text-[#988e7f] hover:text-[#f2b8be]"
                @click="store.discardSkill(pendingSkills[0].skill_id)"
              >
                <X class="h-3 w-3" />
                放弃
              </button>
            </div>
            <p class="mt-0.5 text-[10px] text-[#b4a898]">{{ pendingSkills[0].description }}</p>
            <div class="mt-1.5 flex flex-wrap gap-1.5">
              <button
                v-for="oldSkill in skills"
                :key="`rep-${oldSkill.skill_id}`"
                type="button"
                class="border border-[#c8a05a]/45 bg-[#292013] px-2 py-0.5 text-[10.5px] text-[#ebcd91] transition hover:bg-[#382c1a]"
                @click="store.learnSkill(pendingSkills[0].skill_id, oldSkill.skill_id)"
              >
                替换「{{ oldSkill.name }}」
              </button>
            </div>
          </div>
        </div>

        <!-- 状态效果栏 + 窄屏额外骰池 -->
        <div class="flex flex-wrap items-center justify-between gap-2 border-t border-[#e2ceae]/10 pt-2">
          <div class="flex flex-wrap items-center gap-1.5">
            <span class="text-[10.5px] font-medium text-[#7c7265]">状态：</span>
            <span v-if="player.status_effects.length === 0" class="text-[11px] text-[#5e564b]">
              无异常或增益
            </span>
            <div
              v-for="(ef, idx) in player.status_effects"
              :key="`${ef.name}-${idx}`"
              class="inline-flex items-center gap-1 border px-2 py-0.5 text-[10.5px]"
              :class="
                isBuffEffect(ef.modifier)
                  ? 'border-[#4e8f6d]/50 bg-[#14241c] text-[#9ee0be]'
                  : 'border-[#c2414b]/45 bg-[#261215] text-[#f3b6bc]'
              "
            >
              <Sparkles v-if="isBuffEffect(ef.modifier)" class="h-3 w-3 text-[#76c89f]" />
              <Flame v-else class="h-3 w-3 text-[#df5e68]" />
              <span>{{ ef.name }}</span>
              <span
                class="font-mono-rpg text-[10px]"
                :class="isBuffEffect(ef.modifier) ? 'text-[#76c89f]' : 'text-[#e09198]'"
              >
                ({{
                  Object.entries(ef.modifier)
                    .map(([k, v]) => `${ATTR_LABELS[k] ?? k}${v > 0 ? `+${v}` : v}`)
                    .join(' ')
                }}{{ ef.duration > 0 ? ` · ${ef.duration}回合` : '' }})
              </span>
            </div>
          </div>

          <!-- 窄屏额外骰池（xl 以上已常驻顶栏） -->
          <div class="flex items-center gap-1 xl:hidden">
            <Dices class="h-3.5 w-3.5 text-[#c8a05a]" />
            <span
              v-for="idx in 5"
              :key="idx"
              class="font-mono-rpg flex h-5 min-w-[22px] items-center justify-center border px-1 text-[10px]"
              :class="
                player.extra_dice[idx - 1]
                  ? 'border-[#c8a05a]/70 bg-[#2a2113] font-bold text-[#f2e2be]'
                  : 'border-dashed border-[#e2ceae]/14 bg-[#090807] text-[#554d43]'
              "
            >
              {{ player.extra_dice[idx - 1] ? `d${player.extra_dice[idx - 1]}` : '·' }}
            </span>
          </div>
        </div>
      </div>

      <!-- 右侧区：常驻塔科夫 6×5 二维背包（宽屏直出，悬停显示详情） -->
      <div
        class="bg-[#0e0d0b] p-3"
        :class="mobileTab === 'inventory' ? 'block' : 'hidden xl:block'"
      >
        <TarkovInventory :cell-size="36" :compact="true" :show-inspector="true" />
      </div>
    </div>
  </aside>
</template>
