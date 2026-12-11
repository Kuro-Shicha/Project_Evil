<script setup lang="ts">
import { Compass, Crosshair, Flag, Lock, Swords } from 'lucide-vue-next'
import Phaser from 'phaser'
import { computed, onMounted, onUnmounted, ref, watch } from 'vue'
import { WorldScene } from '../game/WorldScene'
import { useGameStore } from '../stores/gameStore'

const store = useGameStore()
const containerRef = ref<HTMLDivElement | null>(null)

let game: Phaser.Game | null = null
let scene: WorldScene | null = null
let resizeObserver: ResizeObserver | null = null

const worldMeta = computed(() => store.snapshot?.world_meta ?? null)
const canMove = computed(() => store.snapshot?.can_move ?? true)
const moveLockReason = computed(() => store.snapshot?.move_lock_reason ?? null)
const aliveEnemyCount = computed(
  () => (store.snapshot?.node_enemies ?? []).filter((e) => e.is_alive).length,
)

function syncCanvasSize() {
  if (!containerRef.value || !game || !scene) return
  const dpr = Math.min(window.devicePixelRatio || 1, 2)
  const w = Math.max(300, Math.floor(containerRef.value.clientWidth))
  const h = Math.max(200, Math.floor(containerRef.value.clientHeight))
  // 使用 Phaser 原生 scale.setZoom(1 / dpr) + resize(w * dpr, h * dpr)，
  // 确保 ScaleManager.displayScale 与 CSS 尺寸严格同步，彻底消除 HiDPI 点击位置偏移
  game.scale.setZoom(1 / dpr)
  game.scale.resize(Math.round(w * dpr), Math.round(h * dpr))
  game.scale.updateBounds()
  scene.setViewport(w, h, dpr)
}

onMounted(() => {
  if (!containerRef.value) return
  const dpr = Math.min(window.devicePixelRatio || 1, 2)
  const w = Math.max(300, Math.floor(containerRef.value.clientWidth))
  const h = Math.max(200, Math.floor(containerRef.value.clientHeight))

  scene = new WorldScene()
  scene.setNodeClickHandler((nodeId: string) => {
    if (store.isStreaming || store.isCombatActing || store.isGameEnded) return
    void store.moveToNode(nodeId)
  })

  game = new Phaser.Game({
    type: Phaser.AUTO,
    parent: containerRef.value,
    width: Math.round(w * dpr),
    height: Math.round(h * dpr),
    backgroundColor: '#1a1c2c',
    render: {
      antialias: false,
      pixelArt: true,
      roundPixels: true,
    },
    scale: {
      mode: Phaser.Scale.NONE,
      zoom: 1 / dpr,
    },
    scene: [scene],
  })

  game.events.once('ready', () => {
    syncCanvasSize()
    if (store.snapshot && scene) {
      scene.renderSnapshot(store.snapshot, true)
    }
  })

  resizeObserver = new ResizeObserver(() => syncCanvasSize())
  resizeObserver.observe(containerRef.value)
})

onUnmounted(() => {
  resizeObserver?.disconnect()
  resizeObserver = null
  if (game) {
    game.destroy(true)
    game = null
    scene = null
  }
})

watch(
  () => store.snapshot,
  (snap) => {
    if (snap && scene) {
      scene.renderSnapshot(snap)
    }
  },
)

watch(
  () => store.lastTurnFx,
  (fx) => {
    if (fx && scene) {
      scene.playTurnFx(fx)
    }
  },
)
function focusPlayer() {
  scene?.focusCurrentNode(false)
}
</script>

<template>
  <section class="relative w-full overflow-hidden bg-[#1a1c2c]">
    <!-- 全幅 Phaser 游戏视口 -->
    <div ref="containerRef" class="h-full w-full" />

    <!-- 左上角任务目标条 -->
    <div
      v-if="worldMeta?.goal"
      class="pointer-events-none absolute left-3.5 top-3 max-w-[70%]"
    >
      <div
        class="inline-flex items-center gap-1.5 border-2 border-white/40 bg-[#1a1c2c] px-2.5 py-1 text-[11px] text-white"
      >
        <Flag class="h-3 w-3 shrink-0 text-[#ffec27]" />
        <span class="truncate">{{ worldMeta.goal }}</span>
      </div>
    </div>

    <!-- 右上角战斗敌情入口（仅存活战斗中展示） -->
    <div v-if="store.isCombatActive && aliveEnemyCount > 0" class="absolute right-3.5 top-3">
      <button
        type="button"
        class="inline-flex items-center gap-1.5 border-2 border-white bg-[#ff004d] px-2.5 py-1 text-[11px] font-bold text-white shadow-[4px_4px_0_#ffec27] hover:bg-[#29adff] active:translate-x-[4px] active:translate-y-[4px] active:shadow-none"
        @click="store.openCombatView()"
      >
        <Swords class="h-3.5 w-3.5 text-white" />
        进入战斗 · 敌人 ×{{ aliveEnemyCount }}
      </button>
    </div>

    <!-- 左下角移动 / 锁定提示 -->
    <div class="pointer-events-none absolute bottom-3 left-3.5">
      <span
        v-if="!canMove && moveLockReason"
        class="inline-flex items-center gap-1.5 border-2 border-[#ffec27] bg-[#1a1c2c] px-2.5 py-1 text-[11px] font-bold text-[#ffec27]"
      >
        <Lock class="h-3 w-3 shrink-0 text-[#ffec27]" />
        {{ moveLockReason }}
      </span>
      <span
        v-else
        class="inline-flex items-center gap-1.5 border border-[#e2ceae]/14 bg-[#0e0d0b] px-2.5 py-1 text-[11px] text-[#988e7f]"
      >
        <Compass class="h-3 w-3 text-[#c8a05a]" />
        拖拽或滚轮浏览路线 · 点击相邻节点移动
      </span>
    </div>

    <!-- 右下角：定位当前 + 节点图例 -->
    <div class="absolute bottom-3 right-3.5 flex items-center gap-2">
      <button
        type="button"
        class="inline-flex items-center gap-1 border border-[#e2ceae]/16 bg-[#0e0d0b] px-2 py-1 text-[10.5px] text-[#cfc5b4] transition hover:border-[#c8a05a]"
        @click="focusPlayer"
      >
        <Crosshair class="h-3 w-3 text-[#c8a05a]" />
        定位当前
      </button>

      <div
        class="pointer-events-none hidden items-center gap-2.5 border border-[#e2ceae]/12 bg-[#0e0d0b] px-2.5 py-1 text-[10.5px] text-[#857b6e] md:flex"
      >
        <span><strong class="text-[#98d8b7]">营</strong> 城镇</span>
        <span><strong class="text-[#ebcd91]">奇</strong> 事件</span>
        <span><strong class="text-[#f2a6ac]">战</strong> 战斗</span>
        <span><strong class="text-[#e35d67]">精</strong> 精英</span>
        <span><strong class="text-[#e35d67]">终</strong> 首领</span>
      </div>
    </div>
  </section>
</template>
