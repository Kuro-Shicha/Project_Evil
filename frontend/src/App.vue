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
import CombatArena from './components/CombatArena.vue'
import InventoryDragGhost from './components/InventoryDragGhost.vue'
import LootModal from './components/LootModal.vue'
import NarrativeFeed from './components/NarrativeFeed.vue'
import PhaserStage from './components/PhaserStage.vue'
import SettlementModal from './components/SettlementModal.vue'
import SkillRewardModal from './components/SkillRewardModal.vue'
import HomeHub from './components/home/HomeHub.vue'
import { useGameStore } from './stores/gameStore'
import { type NodeType } from './types/game'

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

const isPlayerDead = computed(() => store.isDefeat)
const isVictory = computed(() => store.isVictory)
const isGameEnded = computed(() => store.isGameEnded)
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
    class="flex items-center justify-between gap-2 border-b-4 border-[#1a1c2c] bg-[#ff004d] px-4 py-2 text-xs font-bold text-white"
  >
    <span class="flex items-center gap-2">
      <AlertTriangle class="h-4 w-4 text-white" />
      {{ store.connectionError }}
    </span>
    <button
      type="button"
      class="crpg-btn-ghost px-3 py-1 text-[11px] font-bold"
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
    class="flex min-h-screen w-full flex-col bg-[#f4f4f4] lg:h-screen lg:overflow-hidden"
  >
    <!-- 顶部全局探索状态栏（像素导航：靛蓝底 + 4px 红色底边） -->
    <header
      class="flex shrink-0 flex-wrap items-center justify-between gap-2 border-b-4 border-[#ff004d] bg-[#1a1c2c] px-4 py-2"
    >
      <!-- 左侧：剧本标题 + 当前节点坐标 -->
      <div class="flex min-w-0 flex-wrap items-center gap-2.5">
        <span class="text-[11px] text-white/60">
          {{ worldMeta?.genre || '奇幻' }}
        </span>
        <span class="text-white/40">/</span>
        <h1 class="font-serif-rpg truncate text-sm font-bold text-white">
          {{ worldMeta?.title || '未知世界' }}
        </h1>

        <template v-if="currentNode">
          <span class="text-white/40">|</span>
          <span class="inline-flex items-center gap-1 text-xs text-white">
            <component :is="nodeIcon(currentNode.node_type)" class="h-3.5 w-3.5 text-[#ffec27]" />
            <span class="font-serif-rpg font-bold text-[#ffec27]">{{ currentNode.node_name }}</span>
          </span>
          <span
            v-if="maxLayer > 0"
            class="font-mono-rpg hidden text-[11px] text-white/60 md:inline"
          >
            第 {{ (currentNode.layer ?? 0) + 1 }}/{{ maxLayer + 1 }} 层
          </span>
          <span
            class="font-mono-rpg hidden text-[11px] text-white/60 sm:inline"
          >
            难度 +{{ currentNode.difficulty }}
          </span>
        </template>
      </div>

      <!-- 右侧：远征补给/压力 + 额外骰池 + 探索进度 + 菜单按钮 -->
      <div class="flex flex-wrap items-center gap-2.5">
        <div
          v-if="player"
          class="font-mono-rpg flex items-center gap-2 text-[11px]"
        >
          <span
            class="border-2 border-[#ffec27] bg-[#ffec27]/15 px-1.5 py-0.5 font-bold text-[#ffec27]"
            title="远征金币（可在行商补给站购买遗物、补给或净化服务）"
          >
            金币 {{ player.gold ?? 0 }}
          </span>
          <span
            class="border-2 px-1.5 py-0.5 font-bold"
            :class="
              (player.supplies ?? 0) <= 2
                ? 'border-[#ff004d] bg-[#ff004d]/20 text-[#ff004d]'
                : 'border-white/35 text-[#ffec27]'
            "
            title="远征补给（行军与绕路消耗，耗尽行军会加压并掉血）"
          >
            补给 {{ player.supplies ?? 8 }}/{{ player.max_supplies ?? 12 }}
          </span>
          <span
            class="border-2 px-1.5 py-0.5 font-bold"
            :class="
              (player.stress ?? 0) >= 60
                ? 'border-[#ff004d] bg-[#ff004d]/20 text-[#ff004d]'
                : 'border-white/35 text-white/80'
            "
            title="压力值（≥60 意志/运气 -5，≥85 意志/运气 -10）"
          >
            压力 {{ player.stress ?? 0 }}/{{ player.max_stress ?? 100 }}
          </span>
        </div>

        <div
          v-if="player"
          class="hidden items-center gap-1.5 xl:flex"
          title="额外骰池（每探索 5 个新节点触发运气判定获得）"
        >
          <Dices class="h-3.5 w-3.5 text-[#ffec27]" />
          <div class="flex items-center gap-1">
            <span
              v-for="idx in 5"
              :key="idx"
              class="font-mono-rpg flex h-5 min-w-[24px] items-center justify-center border-2 px-1 text-[10.5px]"
              :class="
                player.extra_dice[idx - 1]
                  ? 'border-[#ffec27] font-bold text-[#ffec27]'
                  : 'border-dashed border-white/40 text-white/40'
              "
            >
              {{ player.extra_dice[idx - 1] ? `d${player.extra_dice[idx - 1]}` : '·' }}
            </span>
          </div>
          <span
            v-if="worldState"
            class="font-mono-rpg ml-1 flex items-center gap-1 border-l-2 border-white/40 pl-2 text-[11px] text-white/60"
          >
            <Compass class="h-3 w-3 text-[#ffec27]" />
            {{ worldState.action_count % 5 }}/5
          </span>
        </div>

        <span
          v-if="store.activeLLM"
          class="hidden items-center gap-1 text-[11px] text-white/60 md:inline-flex"
        >
          <Cpu class="h-3 w-3 text-white/60" />
          {{ store.activeLLM.name }}
        </span>

        <button
          v-if="store.isCombatActive && !store.combatViewOpen"
          type="button"
          class="inline-flex items-center gap-1.5 border-4 border-white bg-[#ff004d] px-2.5 py-1 text-xs font-bold uppercase text-white shadow-[4px_4px_0_#ffec27] hover:bg-[#29adff] hover:shadow-[4px_4px_0_#ff004d] active:translate-x-[4px] active:translate-y-[4px] active:shadow-none"
          @click="store.openCombatView()"
        >
          <Swords class="h-3.5 w-3.5 text-white" />
          返回战斗
        </button>

        <button
          type="button"
          :disabled="store.isStreaming || store.isLoading || store.isCombatActing"
          title="重置当前对局"
          class="crpg-btn-ghost crpg-btn-ghost-on-dark inline-flex items-center gap-1 px-2.5 py-1 text-xs disabled:opacity-40"
          @click="store.resetWorld()"
        >
          <RotateCcw class="h-3.5 w-3.5" />
          <span class="hidden sm:inline">重置</span>
        </button>

        <button
          type="button"
          :disabled="store.isStreaming || store.isCombatActing"
          class="crpg-btn-ghost crpg-btn-ghost-on-dark inline-flex items-center gap-1 px-2.5 py-1 text-xs font-medium disabled:opacity-40"
          @click="store.backToHome()"
        >
          <ArrowLeft class="h-3.5 w-3.5" />
          大厅
        </button>
      </div>
    </header>

    <!-- 独立战斗界面（进入战斗时自动切入，战斗结束后可一键返回探索） -->
    <CombatArena
      v-if="store.combatViewOpen"
      @open-settlement="settlementDismissed = false"
    />

    <!-- 主体游戏视口：左中 [全幅 Phaser 地图舞台 + 底部暗黑地牢角色/背包坞] | 右侧 [贴边极乐迪斯科全高对话栏] -->
    <div v-else class="flex min-h-0 flex-1 flex-col lg:flex-row">
      <!-- 左中主游戏画布区 -->
      <div class="flex min-h-0 min-w-0 flex-1 flex-col">
        <!-- 全幅 Phaser 交互地图与战斗舞台（自动占满上方全部空间！） -->
        <PhaserStage class="min-h-[260px] flex-1" />

        <!-- 底部角色属性与背包操作坞 -->
        <CharacterPanel class="shrink-0 border-t-4 border-[#1a1c2c]" />
      </div>

      <!-- 右侧对话与事件记录栏 -->
      <NarrativeFeed
        class="min-h-[520px] w-full shrink-0 border-t-4 border-[#1a1c2c] lg:min-h-0 lg:w-[410px] lg:border-l-4 lg:border-t-0 xl:w-[460px] 2xl:w-[500px]"
        @open-settlement="settlementDismissed = false"
      />
    </div>

    <LootModal />
    <InventoryDragGhost />
    <SkillRewardModal />
    <SettlementModal
      :open="showSettlement"
      @close="settlementDismissed = true"
    />
  </div>
</template>
