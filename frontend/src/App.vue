<script setup lang="ts">
import {
  AlertTriangle,
  ArrowLeft,
  Compass,
  Cpu,
  Dices,
  Home,
  RotateCcw,
  Sparkles,
  Swords,
} from 'lucide-vue-next'
import { computed, onMounted, ref, watch } from 'vue'
import CharacterPanel from './components/CharacterPanel.vue'
import LootModal from './components/LootModal.vue'
import NarrativeFeed from './components/NarrativeFeed.vue'
import PhaserStage from './components/PhaserStage.vue'
import SettlementModal from './components/SettlementModal.vue'
import HomeHub from './components/home/HomeHub.vue'
import { useGameStore } from './stores/gameStore'
import { NODE_TYPE_META, type NodeType } from './types/game'

const store = useGameStore()
const worldMeta = computed(() => store.snapshot?.world_meta ?? null)
const worldState = computed(() => store.snapshot?.world ?? null)
const currentNode = computed(() => store.snapshot?.current_node ?? null)
const player = computed(() => store.snapshot?.player ?? null)
const maxLayer = computed(() => {
  const nodes = store.snapshot?.all_nodes ?? []
  if (nodes.length === 0) return 0
  return Math.max(...nodes.map((n) => n.layer ?? 0))
})

const isPlayerDead = computed(
  () => store.snapshot?.player?.is_alive === false || store.snapshot?.game_status === 'defeat',
)
const isVictory = computed(() => store.snapshot?.game_status === 'victory')
const isGameEnded = computed(() => isPlayerDead.value || isVictory.value)
const settlementDismissed = ref(false)

const showSettlement = computed(
  () =>
    store.activeView === 'play' &&
    isGameEnded.value &&
    !store.isStreaming &&
    !settlementDismissed.value,
)

watch(
  () => [isGameEnded.value, store.activeView],
  ([ended]) => {
    if (!ended) {
      settlementDismissed.value = false
    }
  },
)

function nodeIcon(type: NodeType) {
  if (type === 'town') return Home
  if (type === 'combat') return Swords
  return Sparkles
}

onMounted(() => {
  store.bootstrap()
})
</script>

<template>
  <!-- 全局断连警示条 -->
  <div
    v-if="store.connectionError"
    class="flex items-center justify-between border-b border-[#c2414b]/60 bg-[#261114] px-4 py-2 text-xs text-[#f3b6bc]"
  >
    <span class="flex items-center gap-2">
      <AlertTriangle class="h-4 w-4 text-[#e06c75]" />
      {{ store.connectionError }}
    </span>
    <button
      type="button"
      class="border border-[#c2414b]/60 bg-[#36171b] px-3 py-0.5 text-[11px] font-medium text-[#f8d0d4] transition hover:bg-[#492026]"
      @click="store.bootstrap()"
    >
      重试连接
    </button>
  </div>

  <!-- 经典 RPG 主菜单大厅 -->
  <HomeHub v-if="store.activeView === 'home'" />

  <!-- 全屏无留白游戏客户端 HUD（杀戮尖塔顶栏 + 左中舞台与暗黑地牢底坞 + 右侧极乐迪斯科全高对话栏） -->
  <div
    v-else
    class="flex min-h-screen w-full flex-col bg-[#0a0908] lg:h-screen lg:overflow-hidden"
  >
    <!-- 顶部《杀戮尖塔》式全局探索状态栏（边到边贴合，44px 高） -->
    <header
      class="flex shrink-0 flex-wrap items-center justify-between gap-2 border-b border-[#c8a05a]/28 bg-[#0c0b09] px-3.5 py-1.5 shadow-[0_4px_16px_rgba(0,0,0,0.6)]"
    >
      <!-- 左侧：剧本标题 + 当前节点坐标 -->
      <div class="flex min-w-0 flex-wrap items-center gap-2.5">
        <span
          class="border border-[#c8a05a]/45 bg-[#211a10] px-2 py-0.5 text-[10.5px] font-semibold text-[#ebcd91]"
        >
          {{ worldMeta?.genre || '暗黑奇幻' }}
        </span>
        <h1 class="font-serif-rpg truncate text-sm font-bold tracking-wide text-[#f2e7d3]">
          {{ worldMeta?.title || '未知世界' }}
        </h1>

        <template v-if="currentNode">
          <span class="text-[#564e44]">|</span>
          <span
            class="inline-flex items-center gap-1 border px-1.5 py-0.5 text-[10.5px] font-medium"
            :class="NODE_TYPE_META[currentNode.node_type].badgeClass"
          >
            <component :is="nodeIcon(currentNode.node_type)" class="h-3 w-3" />
            {{ NODE_TYPE_META[currentNode.node_type].label }}
          </span>
          <span class="font-serif-rpg text-xs font-bold text-[#e6dfd1]">
            {{ currentNode.node_name }}
          </span>
          <span
            v-if="maxLayer > 0"
            class="font-mono-rpg hidden text-[11px] text-[#988e7f] md:inline"
          >
            第 {{ (currentNode.layer ?? 0) + 1 }}/{{ maxLayer + 1 }} 层
          </span>
          <span
            class="font-mono-rpg hidden border border-[#e2ceae]/12 bg-[#14120f] px-1.5 py-0.5 text-[10.5px] text-[#988e7f] sm:inline"
          >
            难度 +{{ currentNode.difficulty }}
          </span>
        </template>
      </div>

      <!-- 右侧：常驻额外骰池 + 探索进度 + 模型 + 菜单按钮 -->
      <div class="flex flex-wrap items-center gap-2">
        <!-- 顶部常驻额外骰池（类似杀戮尖塔遗物/药水槽） -->
        <div
          v-if="player"
          class="hidden items-center gap-1.5 border border-[#e2ceae]/12 bg-[#13110e] px-2 py-0.5 xl:flex"
          title="额外骰池（每探索 5 个新节点触发运气判定获得）"
        >
          <Dices class="h-3.5 w-3.5 text-[#c8a05a]" />
          <div class="flex items-center gap-1">
            <span
              v-for="idx in 5"
              :key="idx"
              class="font-mono-rpg flex h-5 min-w-[24px] items-center justify-center border px-1 text-[10.5px]"
              :class="
                player.extra_dice[idx - 1]
                  ? 'border-[#c8a05a]/70 bg-[#2a2113] font-bold text-[#f2e2be]'
                  : 'border-dashed border-[#e2ceae]/14 bg-[#090807] text-[#554d43]'
              "
            >
              {{ player.extra_dice[idx - 1] ? `d${player.extra_dice[idx - 1]}` : '·' }}
            </span>
          </div>
          <span
            v-if="worldState"
            class="font-mono-rpg ml-1 flex items-center gap-1 border-l border-[#e2ceae]/12 pl-2 text-[10.5px] text-[#988e7f]"
          >
            <Compass class="h-3 w-3 text-[#c8a05a]/80" />
            新节点 {{ worldState.action_count % 5 }}/5
          </span>
        </div>

        <span
          v-if="store.activeLLM"
          class="hidden items-center gap-1 border border-[#4e8f6d]/40 bg-[#14231b] px-2 py-1 text-[11px] text-[#98d8b7] md:inline-flex"
        >
          <Cpu class="h-3 w-3 text-[#67b88f]" />
          {{ store.activeLLM.name }}
        </span>

        <button
          type="button"
          :disabled="store.isStreaming || store.isLoading"
          title="重置当前对局"
          class="crpg-btn-ghost inline-flex items-center gap-1 px-2.5 py-1 text-xs disabled:opacity-40"
          @click="store.resetWorld()"
        >
          <RotateCcw class="h-3.5 w-3.5" />
          <span class="hidden sm:inline">重置</span>
        </button>

        <button
          type="button"
          :disabled="store.isStreaming"
          class="crpg-btn-ghost inline-flex items-center gap-1 px-2.5 py-1 text-xs font-medium disabled:opacity-40"
          @click="store.backToHome()"
        >
          <ArrowLeft class="h-3.5 w-3.5" />
          大厅
        </button>
      </div>
    </header>

    <!-- 主体游戏视口：左中 [全幅 Phaser 地图舞台 + 底部暗黑地牢角色/背包坞] | 右侧 [贴边极乐迪斯科全高对话栏] -->
    <div class="flex min-h-0 flex-1 flex-col lg:flex-row">
      <!-- 左中主游戏画布区 -->
      <div class="flex min-h-0 min-w-0 flex-1 flex-col">
        <!-- 全幅 Phaser 交互地图与战斗舞台（自动占满上方全部空间！） -->
        <PhaserStage class="min-h-[260px] flex-1" />

        <!-- 底部《暗黑地牢》式常驻角色属性与塔科夫背包操作坞 -->
        <CharacterPanel class="shrink-0 border-t border-[#c8a05a]/30" />
      </div>

      <!-- 右侧贴边全高《极乐迪斯科》式对话与事件记录栏 -->
      <NarrativeFeed
        class="min-h-[520px] w-full shrink-0 border-t border-[#c8a05a]/28 lg:min-h-0 lg:w-[410px] lg:border-l lg:border-t-0 xl:w-[460px] 2xl:w-[500px]"
        @open-settlement="settlementDismissed = false"
      />
    </div>

    <LootModal />
    <SettlementModal
      :open="showSettlement"
      @close="settlementDismissed = true"
    />
  </div>
</template>
