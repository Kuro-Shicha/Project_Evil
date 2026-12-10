<script setup lang="ts">
import {
  Backpack,
  Dices,
  Flame,
  Heart,
  ScrollText,
  ShieldAlert,
  Sparkles,
  User,
} from 'lucide-vue-next'
import { computed, ref } from 'vue'
import { useGameStore } from '../stores/gameStore'
import { ATTR_LABELS, EVENT_TYPE_META, type AttrKey } from '../types/game'
import TarkovInventory from './TarkovInventory.vue'

const store = useGameStore()
const player = computed(() => store.snapshot?.player ?? null)
const world = computed(() => store.snapshot?.world ?? null)
const currentNode = computed(() => store.snapshot?.current_node ?? null)

const activeSubTab = ref<'stats' | 'inventory'>('stats')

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

function attrDelta(key: AttrKey): number {
  if (!player.value) return 0
  return player.value.effective_attributes[key] - player.value.attributes[key]
}

function attrBarWidth(key: AttrKey): string {
  if (!player.value) return '0%'
  const val = Math.max(0, Math.min(100, player.value.effective_attributes[key]))
  return `${val}%`
}
</script>

<template>
  <aside class="crpg-panel flex flex-col overflow-hidden">
    <!-- 常驻角色名册与血蓝双槽（无论切到属性还是背包都时刻可见） -->
    <div class="shrink-0 border-b border-[#e0ceb1]/12 bg-[#13110e] px-4 py-3">
      <div class="flex flex-wrap items-center justify-between gap-3">
        <div class="flex items-center gap-3">
          <div
            class="flex h-10 w-10 items-center justify-center border border-[#c59f60]/50 bg-[#1e1912] text-[#e5c78e] shadow-inner"
          >
            <User class="h-5 w-5" />
          </div>
          <div>
            <div class="flex items-center gap-2">
              <h2 class="font-serif-rpg text-base font-bold tracking-wide text-[#f2e8d5]">
                {{ player?.name ?? '加载中...' }}
              </h2>
              <span
                class="border px-1.5 py-0.5 text-[10px] font-semibold"
                :class="
                  player?.is_alive
                    ? 'border-[#4e8f6d]/45 bg-[#17281f] text-[#98d8b7]'
                    : 'border-[#c2414b]/55 bg-[#2a1316] text-[#f3a8ae]'
                "
              >
                {{ player?.is_alive ? '存活' : '已阵亡' }}
              </span>
            </div>
            <p class="mt-0.5 text-[11px] text-[#8a8072]">
              六维属性 · 额外骰池上限 5
            </p>
          </div>
        </div>

        <!-- 紧凑双栏生命与灵力计量槽 -->
        <div v-if="player" class="grid min-w-[210px] flex-1 grid-cols-2 gap-3 sm:max-w-[280px]">
          <div>
            <div class="mb-1 flex items-center justify-between text-[11px]">
              <span class="flex items-center gap-1 font-medium text-[#e69ca2]">
                <Heart class="h-3 w-3 fill-[#c2414b]/40 text-[#d85a64]" />
                生命
              </span>
              <span class="font-mono-rpg text-[11px] text-[#ebe3d5]">
                {{ player.hp }}<span class="text-[#7c7265]">/{{ player.max_hp }}</span>
              </span>
            </div>
            <div class="h-2 w-full overflow-hidden border border-[#e0ceb1]/12 bg-[#090807]">
              <div
                class="h-full bg-gradient-to-r from-[#872129] via-[#be3b45] to-[#e0656f] transition-all duration-500"
                :style="{ width: `${hpPercent}%` }"
              />
            </div>
          </div>

          <div>
            <div class="mb-1 flex items-center justify-between text-[11px]">
              <span class="flex items-center gap-1 font-medium text-[#9ec7ec]">
                <Sparkles class="h-3 w-3 text-[#5b97cc]" />
                魔力
              </span>
              <span class="font-mono-rpg text-[11px] text-[#ebe3d5]">
                {{ player.mp }}<span class="text-[#7c7265]">/{{ player.max_mp }}</span>
              </span>
            </div>
            <div class="h-2 w-full overflow-hidden border border-[#e0ceb1]/12 bg-[#090807]">
              <div
                class="h-full bg-gradient-to-r from-[#234d75] via-[#3c78b0] to-[#6ca9de] transition-all duration-500"
                :style="{ width: `${mpPercent}%` }"
              />
            </div>
          </div>
        </div>
      </div>

      <!-- 若有异常/增益状态则直接在顶部显著提示 -->
      <div
        v-if="player && player.status_effects.length > 0"
        class="mt-2.5 flex flex-wrap items-center gap-1.5 border-t border-[#e0ceb1]/10 pt-2"
      >
        <span class="flex items-center gap-1 text-[10.5px] text-[#9a8f80]">
          <ShieldAlert class="h-3 w-3 text-[#c59f60]" />
          状态效果：
        </span>
        <div
          v-for="(ef, idx) in player.status_effects"
          :key="`${ef.name}-${idx}`"
          class="inline-flex items-center gap-1 border border-[#c2414b]/45 bg-[#261215] px-2 py-0.5 text-[11px] text-[#f3b6bc]"
        >
          <Flame class="h-3 w-3 text-[#df5e68]" />
          <span>{{ ef.name }}</span>
          <span class="font-mono-rpg text-[10px] text-[#e09198]">
            ({{
              Object.entries(ef.modifier)
                .map(([k, v]) => `${ATTR_LABELS[k] ?? k}${v > 0 ? `+${v}` : v}`)
                .join(' ')
            }})
          </span>
        </div>
      </div>
    </div>

    <!-- 子页签切换栏：I · 属性与命骰 / II · 行囊格位 -->
    <div class="flex shrink-0 border-b border-[#e0ceb1]/12 bg-[#0e0d0b] px-2">
      <button
        type="button"
        class="relative flex items-center gap-1.5 px-3.5 py-2 text-xs font-medium transition"
        :class="
          activeSubTab === 'stats'
            ? 'text-[#f0e2c6]'
            : 'text-[#857b6e] hover:text-[#cfc5b4]'
        "
        @click="activeSubTab = 'stats'"
      >
        <ScrollText class="h-3.5 w-3.5 text-[#c59f60]" />
        <span>属性与骰池</span>
        <span
          v-if="activeSubTab === 'stats'"
          class="absolute inset-x-2 bottom-0 h-[2px] bg-[#c59f60]"
        />
      </button>

      <button
        type="button"
        class="relative flex items-center gap-1.5 px-3.5 py-2 text-xs font-medium transition"
        :class="
          activeSubTab === 'inventory'
            ? 'text-[#f0e2c6]'
            : 'text-[#857b6e] hover:text-[#cfc5b4]'
        "
        @click="activeSubTab = 'inventory'"
      >
        <Backpack class="h-3.5 w-3.5 text-[#c59f60]" />
        <span>物品栏</span>
        <span
          class="font-mono-rpg border border-[#e0ceb1]/15 bg-[#171512] px-1.5 py-0.2 text-[10px] text-[#b8ad9d]"
        >
          {{ itemCount }}
        </span>
        <span
          v-if="activeSubTab === 'inventory'"
          class="absolute inset-x-2 bottom-0 h-[2px] bg-[#c59f60]"
        />
      </button>
    </div>

    <!-- 页签内容区 -->
    <div v-if="player" class="min-h-0 flex-1 overflow-y-auto p-4">
      <!-- 页签 I：六维属性铭牌 + 额外骰池 + 区域手记 -->
      <div v-if="activeSubTab === 'stats'" class="space-y-4">
        <div class="space-y-2">
          <div class="flex items-center justify-between">
            <span class="crpg-kicker">六维属性</span>
            <span class="font-mono-rpg text-[10.5px] text-[#7c7265]">有效 / 基础</span>
          </div>

          <div class="grid grid-cols-2 gap-2 sm:grid-cols-3">
            <div
              v-for="key in attrKeys"
              :key="key"
              class="crpg-inset flex flex-col justify-between p-2.5 transition hover:border-[#c59f60]/35"
            >
              <div class="flex items-center justify-between text-xs">
                <span class="font-serif-rpg font-semibold text-[#cfc5b4]">
                  {{ ATTR_LABELS[key] }}
                </span>
                <span
                  v-if="attrDelta(key) !== 0"
                  class="font-mono-rpg text-[10.5px] font-bold"
                  :class="attrDelta(key) < 0 ? 'text-[#e06c75]' : 'text-[#76c89f]'"
                >
                  {{ attrDelta(key) > 0 ? `+${attrDelta(key)}` : attrDelta(key) }}
                </span>
              </div>

              <div class="mt-1 flex items-baseline justify-between font-mono-rpg">
                <span
                  class="text-lg font-bold leading-none"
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
                <span class="text-[10.5px] text-[#6e6559]">
                  基础 {{ player.attributes[key] }}
                </span>
              </div>

              <div class="mt-2 h-1 w-full overflow-hidden bg-[#1a1714]">
                <div
                  class="h-full bg-[#c59f60]/70 transition-all duration-300"
                  :style="{ width: attrBarWidth(key) }"
                />
              </div>
            </div>
          </div>
        </div>

        <!-- 额外命骰槽位 -->
        <div class="space-y-2 border-t border-[#e0ceb1]/10 pt-3.5">
          <div class="flex items-center justify-between">
            <span class="flex items-center gap-1.5 text-xs font-semibold text-[#dfd6c7]">
              <Dices class="h-3.5 w-3.5 text-[#c59f60]" />
              额外骰池 ({{ player.extra_dice.length }}/5)
            </span>
            <span v-if="world" class="font-mono-rpg text-[10.5px] text-[#857b6e]">
              新节点 {{ world.action_count % 5 }}/5
            </span>
          </div>

          <div class="grid grid-cols-5 gap-2">
            <div
              v-for="idx in 5"
              :key="idx"
              class="font-mono-rpg flex h-10 items-center justify-center border text-xs transition"
              :class="
                player.extra_dice[idx - 1]
                  ? 'border-[#c59f60]/65 bg-gradient-to-b from-[#282014] to-[#1a150d] font-bold text-[#f3e3c2] shadow-[inset_0_1px_0_rgba(255,235,190,0.18)]'
                  : 'border-dashed border-[#e0ceb1]/12 bg-[#0b0a08] text-[#574f45]'
              "
            >
              {{ player.extra_dice[idx - 1] ? `d${player.extra_dice[idx - 1]}` : '·' }}
            </div>
          </div>
        </div>

        <!-- 当前节点与随机事件状态 -->
        <div v-if="currentNode" class="space-y-2 border-t border-[#e0ceb1]/10 pt-3">
          <div class="flex flex-wrap items-center justify-between gap-2">
            <span class="crpg-kicker">当前节点 · {{ currentNode.node_name }}</span>
            <span
              v-if="currentNode.active_event"
              class="border px-1.5 py-0.5 text-[10px] font-medium"
              :class="
                currentNode.event_resolved
                  ? 'border-[#e0ceb1]/14 bg-[#14120f] text-[#7c7265]'
                  : EVENT_TYPE_META[currentNode.active_event.event_type].badgeClass
              "
            >
              {{ EVENT_TYPE_META[currentNode.active_event.event_type].label }} ·
              {{ currentNode.event_resolved ? '已结束' : '进行中' }}
            </span>
          </div>
          <p
            v-if="currentNode.active_event"
            class="border-l-2 border-[#c59f60]/60 bg-[#14120f] px-2.5 py-1.5 text-xs leading-relaxed text-[#dfd6c7]"
          >
            <strong class="text-[#e5c78e]">{{ currentNode.active_event.title }}：</strong>
            {{ currentNode.active_event.description }}
          </p>
          <p class="font-serif-rpg text-xs leading-relaxed text-[#9e9384]">
            {{ currentNode.description }}
          </p>
        </div>
      </div>

      <!-- 页签 II：塔科夫二维行囊 + 内联器物详单 -->
      <div v-else>
        <TarkovInventory :cell-size="42" :compact="true" :show-inspector="true" />
      </div>
    </div>
  </aside>
</template>
