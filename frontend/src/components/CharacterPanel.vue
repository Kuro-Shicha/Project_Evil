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
} from 'lucide-vue-next'
import { computed, ref } from 'vue'
import { useGameStore } from '../stores/gameStore'
import { ATTR_LABELS, type AttrKey, type Skill } from '../types/game'
import {
  ATTR_KEYS as attrKeys,
  attrDelta as entityAttrDelta,
  barPercent,
  isBuffEffect,
} from '../utils/gameFormat'
import PendingSkillBanner from './PendingSkillBanner.vue'
import TarkovInventory from './TarkovInventory.vue'

const store = useGameStore()
const player = computed(() => store.snapshot?.player ?? null)
const world = computed(() => store.snapshot?.world ?? null)

// 窄屏 (< xl) 下在底部操作坞内切换属性 / 物品栏；宽屏 (>= xl) 同屏双栏直出
const mobileTab = ref<'stats' | 'inventory'>('stats')

const hpPercent = computed(() =>
  player.value ? barPercent(player.value.hp, player.value.max_hp) : 0,
)
const mpPercent = computed(() =>
  player.value ? barPercent(player.value.mp, player.value.max_mp) : 0,
)

const itemCount = computed(() => player.value?.inventory?.items.length ?? 0)
const skills = computed(() => player.value?.skills ?? [])
const pendingSkills = computed(() => player.value?.pending_skills ?? [])
const inCombat = computed(() => store.isCombatActive)
const isGameEnded = computed(() => store.isGameEnded)

function canCastSkill(skill: Skill): boolean {
  if (!player.value || store.isStreaming || store.isCombatActing || isGameEnded.value) return false
  if (inCombat.value && (skill.current_cooldown ?? 0) > 0) return false
  if (player.value.mp < skill.mp_cost) return false
  if (skill.target_type === 'enemy' && !inCombat.value) return false
  return true
}

function triggerSkill(skill: Skill) {
  if (!canCastSkill(skill)) return
  if (inCombat.value || skill.target_type === 'self') {
    const targetId =
      skill.target_type === 'enemy'
        ? (store.snapshot?.node_enemies ?? []).find((e) => e.is_alive)?.entity_id ?? null
        : null
    void store.performCombatSkill(skill.skill_id, targetId)
    return
  }
  void store.sendAction(`释放技能「${skill.name}」`)
}

function attrDelta(key: AttrKey): number {
  return player.value ? entityAttrDelta(player.value, key) : 0
}
</script>

<template>
  <!-- 底部角色属性与物品栏操作坞（像素风：白底粗框、硬切状态） -->
  <aside v-if="player" class="bg-white">
    <!-- 窄屏页签切换条 -->
    <div class="flex border-b-2 border-[#1a1c2c] bg-[#f4f4f4] px-3 xl:hidden">
      <button
        type="button"
        class="relative flex items-center gap-1.5 px-3 py-2 text-xs font-bold"
        :class="mobileTab === 'stats' ? 'text-[#1a1c2c]' : 'text-[#1a1c2c]/60'"
        @click="mobileTab = 'stats'"
      >
        <ScrollText class="h-3.5 w-3.5 text-[#ff004d]" />
        角色属性
        <span
          v-if="mobileTab === 'stats'"
          class="absolute inset-x-2 bottom-0 h-[4px] bg-[#ff004d]"
        />
      </button>
      <button
        type="button"
        class="relative flex items-center gap-1.5 px-3 py-2 text-xs font-bold"
        :class="mobileTab === 'inventory' ? 'text-[#1a1c2c]' : 'text-[#1a1c2c]/60'"
        @click="mobileTab = 'inventory'"
      >
        <Backpack class="h-3.5 w-3.5 text-[#ff004d]" />
        物品栏 ({{ itemCount }})
        <span
          v-if="mobileTab === 'inventory'"
          class="absolute inset-x-2 bottom-0 h-[4px] bg-[#ff004d]"
        />
      </button>
    </div>

    <div class="grid grid-cols-1 xl:grid-cols-[minmax(320px,1fr)_auto]">
      <!-- 左侧区：角色状态、六维属性、技能与状态效果 -->
      <div
        class="flex flex-col justify-between gap-3 p-3.5 xl:border-r-2 xl:border-[#1a1c2c]"
        :class="mobileTab === 'stats' ? 'flex' : 'hidden xl:flex'"
      >
        <!-- 名称 + 像素血蓝条 -->
        <div class="flex flex-wrap items-center gap-4">
          <div class="flex items-center gap-2.5">
            <div
              class="flex h-10 w-10 shrink-0 items-center justify-center border-2 border-[#1a1c2c] bg-[#ffec27] text-[#1a1c2c]"
            >
              <User class="h-5 w-5" />
            </div>
            <div>
              <div class="flex items-center gap-2">
                <h2 class="font-serif-rpg text-base font-bold text-[#1a1c2c]">
                  {{ player.name }}
                </h2>
                <span
                  v-if="!player.is_alive"
                  class="border-2 border-[#1a1c2c] bg-[#ff004d] px-1.5 py-0.5 text-[10px] font-bold text-white"
                >
                  已阵亡
                </span>
              </div>
              <div class="font-mono-rpg mt-0.5 text-[10.5px] text-[#1a1c2c]/60">
                探索 #{{ world?.action_count ?? 0 }}
              </div>
            </div>
          </div>

          <div class="grid min-w-[210px] flex-1 grid-cols-2 gap-4">
            <div>
              <div class="mb-1 flex items-center justify-between text-[11px]">
                <span class="flex items-center gap-1 font-bold text-[#1a1c2c]">
                  <Heart class="h-3 w-3 text-[#00e436]" />
                  生命
                </span>
                <span class="font-mono-rpg font-bold text-[#1a1c2c]">
                  {{ player.hp }}<span class="font-normal text-[#1a1c2c]/45">/{{ player.max_hp }}</span>
                </span>
              </div>
              <div class="rpg-bar-track h-3 w-full overflow-hidden">
                <div
                  class="h-full bg-[#00e436]"
                  :style="{ width: `${hpPercent}%` }"
                />
              </div>
            </div>

            <div>
              <div class="mb-1 flex items-center justify-between text-[11px]">
                <span class="flex items-center gap-1 font-bold text-[#1a1c2c]">
                  <Sparkles class="h-3 w-3 text-[#29adff]" />
                  魔力
                </span>
                <span class="font-mono-rpg font-bold text-[#1a1c2c]">
                  {{ player.mp }}<span class="font-normal text-[#1a1c2c]/45">/{{ player.max_mp }}</span>
                </span>
              </div>
              <div class="rpg-bar-track h-3 w-full overflow-hidden">
                <div
                  class="h-full bg-[#29adff]"
                  :style="{ width: `${mpPercent}%` }"
                />
              </div>
            </div>
          </div>
        </div>

        <!-- 六维属性 -->
        <div class="grid grid-cols-3 gap-x-4 gap-y-2 border-t-2 border-[#1a1c2c]/20 pt-2.5 sm:grid-cols-6">
          <div
            v-for="key in attrKeys"
            :key="key"
            class="flex flex-col"
          >
            <div class="flex items-center justify-between text-[10.5px] text-[#1a1c2c]/60">
              <span>{{ ATTR_LABELS[key] }}</span>
              <span
                v-if="attrDelta(key) !== 0"
                class="font-mono-rpg px-0.5 text-[10px] font-bold"
                :class="attrDelta(key) < 0 ? 'text-[#ff004d]' : 'bg-[#00e436] text-[#1a1c2c]'"
              >
                {{ attrDelta(key) > 0 ? `+${attrDelta(key)}` : attrDelta(key) }}
              </span>
            </div>
            <div class="font-mono-rpg mt-0.5 flex items-baseline gap-1">
              <span
                class="text-base font-bold leading-none"
                :class="attrDelta(key) < 0 ? 'text-[#ff004d]' : 'text-[#1a1c2c]'"
              >
                {{ player.effective_attributes[key] }}
              </span>
              <span class="text-[9.5px] text-[#1a1c2c]/45">/{{ player.attributes[key] }}</span>
            </div>
          </div>
        </div>

        <!-- 技能快捷栏 -->
        <div class="border-t-2 border-[#1a1c2c]/20 pt-2">
          <div class="mb-1.5 flex items-center justify-between text-[10.5px] text-[#1a1c2c]/60">
            <span class="flex items-center gap-1 font-bold text-[#1a1c2c]">
              <Wand2 class="h-3 w-3 text-[#29adff]" />
              技能 ({{ skills.length }}/4)
            </span>
          </div>
          <div class="grid grid-cols-2 gap-1.5 sm:grid-cols-4">
            <button
              v-for="skill in skills"
              :key="skill.skill_id"
              type="button"
              :disabled="!canCastSkill(skill)"
              :title="`${skill.name}（${ATTR_LABELS[skill.attr_name] ?? skill.attr_name} · ${skill.mp_cost} MP）\n${skill.description}`"
              class="group flex flex-col items-start border-2 px-2 py-1.5 text-left"
              :class="
                canCastSkill(skill)
                  ? 'border-[#1a1c2c] bg-white text-[#1a1c2c] hover:bg-[#29adff] hover:text-white'
                  : 'cursor-not-allowed border-[#1a1c2c]/20 text-[#1a1c2c]/45 opacity-50'
              "
              @click="triggerSkill(skill)"
            >
              <div class="flex w-full items-center justify-between gap-1">
                <span class="truncate text-[11px] font-semibold">{{ skill.name }}</span>
                <span class="font-mono-rpg shrink-0 bg-[#29adff] px-1 text-[10px] font-bold text-white">
                  {{ skill.mp_cost }}MP
                </span>
              </div>
              <span class="mt-0.5 truncate text-[9.5px] text-[#1a1c2c]/60 group-hover:text-white">
                {{ ATTR_LABELS[skill.attr_name] ?? skill.attr_name }} ·
                {{ skill.target_type === 'self' ? '自身' : '敌方' }}
              </span>
            </button>
          </div>

          <!-- 技能栏满 4 个时的新技能领悟替换条 -->
          <PendingSkillBanner
            v-if="pendingSkills.length > 0"
            :pending-skill="pendingSkills[0]"
            :skills="skills"
            variant="panel"
            @learn="store.learnSkill"
            @discard="store.discardSkill"
          />
        </div>

        <!-- 状态效果栏 + 窄屏额外骰池 -->
        <div class="flex flex-wrap items-center justify-between gap-2 border-t-2 border-[#1a1c2c]/20 pt-2">
          <div class="flex flex-wrap items-center gap-x-3 gap-y-1">
            <span class="text-[10.5px] text-[#1a1c2c]/60">状态：</span>
            <span v-if="player.status_effects.length === 0" class="text-[11px] text-[#1a1c2c]/45">
              无
            </span>
            <span
              v-for="(ef, idx) in player.status_effects"
              :key="`${ef.name}-${idx}`"
              class="inline-flex items-center gap-1 px-1 py-0.5 text-[11px] font-bold"
              :class="isBuffEffect(ef.modifier) ? 'bg-[#00e436] text-[#1a1c2c]' : 'bg-[#ff004d] text-white'"
            >
              <Sparkles v-if="isBuffEffect(ef.modifier)" class="h-3 w-3" />
              <Flame v-else class="h-3 w-3" />
              <span>{{ ef.name }}</span>
              <span class="font-mono-rpg text-[10px] opacity-85">
                ({{
                  Object.entries(ef.modifier)
                    .map(([k, v]) => `${ATTR_LABELS[k] ?? k}${v > 0 ? `+${v}` : v}`)
                    .join(' ')
                }}{{ ef.duration > 0 ? ` · ${ef.duration}T` : '' }})
              </span>
            </span>
          </div>

          <div class="flex items-center gap-1 xl:hidden">
            <Dices class="h-3.5 w-3.5 text-[#ff004d]" />
            <span
              v-for="idx in 5"
              :key="idx"
              class="font-mono-rpg flex h-5 min-w-[22px] items-center justify-center border-2 px-1 text-[10px]"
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
      </div>

      <!-- 右侧区：物品栏 -->
      <div
        class="bg-[#f4f4f4] p-3"
        :class="mobileTab === 'inventory' ? 'block' : 'hidden xl:block'"
      >
        <TarkovInventory :cell-size="36" :compact="true" :show-inspector="true" />
      </div>
    </div>
  </aside>
</template>
