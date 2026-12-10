<script setup lang="ts">
import { Compass, Flag, Lock, Swords } from 'lucide-vue-next'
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
  game.scale.resize(Math.round(w * dpr), Math.round(h * dpr))
  if (game.canvas) {
    game.canvas.style.width = `${w}px`
    game.canvas.style.height = `${h}px`
  }
  scene.setViewport(w, h, dpr)
}

onMounted(() => {
  if (!containerRef.value) return
  const dpr = Math.min(window.devicePixelRatio || 1, 2)
  const w = Math.max(300, Math.floor(containerRef.value.clientWidth))
  const h = Math.max(200, Math.floor(containerRef.value.clientHeight))

  scene = new WorldScene()
  scene.setNodeClickHandler((nodeId: string, nodeName: string, visited: boolean) => {
    if (store.isStreaming) return
    store.sendAction(visited ? `前往${nodeName}` : `探索${nodeName}（${nodeId}）`)
  })

  game = new Phaser.Game({
    type: Phaser.AUTO,
    parent: containerRef.value,
    width: Math.round(w * dpr),
    height: Math.round(h * dpr),
    backgroundColor: '#0e0c0a',
    render: {
      antialias: true,
      pixelArt: false,
      roundPixels: false,
    },
    scale: {
      mode: Phaser.Scale.NONE,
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
  { deep: true },
)

watch(
  () => store.lastTurnFx,
  (fx) => {
    if (fx && scene) {
      scene.playTurnFx(fx)
    }
  },
)
</script>

<template>
  <section class="relative w-full overflow-hidden bg-[#0e0c0a]">
    <!-- 全幅 Phaser 3 游戏视口 -->
    <div ref="containerRef" class="h-full w-full" />

    <!-- 左上角悬浮任务目标条 -->
    <div
      v-if="worldMeta?.goal"
      class="pointer-events-none absolute left-3.5 top-3 max-w-[70%]"
    >
      <div
        class="inline-flex items-center gap-1.5 border border-[#c8a05a]/25 bg-[#0c0b09]/85 px-2.5 py-1 text-[11px] text-[#cfc5b4] backdrop-blur-[2px]"
      >
        <Flag class="h-3 w-3 shrink-0 text-[#c8a05a]" />
        <span class="truncate">{{ worldMeta.goal }}</span>
      </div>
    </div>

    <!-- 右上角战斗敌情警示 -->
    <div v-if="aliveEnemyCount > 0" class="pointer-events-none absolute right-3.5 top-3">
      <span
        class="inline-flex items-center gap-1.5 border border-[#c2414b]/60 bg-[#2a1215]/92 px-2.5 py-1 text-[11px] font-semibold text-[#f3b2b8]"
      >
        <Swords class="h-3.5 w-3.5 text-[#e35d67]" />
        战斗中 · 存活敌人 ×{{ aliveEnemyCount }}
      </span>
    </div>

    <!-- 左下角移动 / 锁定提示 -->
    <div class="pointer-events-none absolute bottom-3 left-3.5">
      <span
        v-if="!canMove && moveLockReason"
        class="inline-flex items-center gap-1.5 border border-[#c8a05a]/50 bg-[#12100d]/92 px-2.5 py-1 text-[11px] text-[#ebcd91]"
      >
        <Lock class="h-3 w-3 shrink-0 text-[#c8a05a]" />
        {{ moveLockReason }}
      </span>
      <span
        v-else
        class="inline-flex items-center gap-1.5 border border-[#e2ceae]/14 bg-[#0c0b09]/85 px-2.5 py-1 text-[11px] text-[#988e7f]"
      >
        <Compass class="h-3 w-3 text-[#c8a05a]" />
        点击亮起节点探索移动
      </span>
    </div>

    <!-- 右下角节点图例 -->
    <div
      class="pointer-events-none absolute bottom-3 right-3.5 hidden items-center gap-2.5 border border-[#e2ceae]/10 bg-[#0c0b09]/80 px-2.5 py-1 text-[10px] text-[#857b6e] md:flex"
    >
      <span><strong class="text-[#98d8b7]">营</strong> 城镇</span>
      <span><strong class="text-[#e7ca94]">奇</strong> 事件</span>
      <span><strong class="text-[#f3a8ae]">战</strong> 战斗</span>
      <span><strong class="text-[#f3a8ae]">终</strong> 终局</span>
    </div>
  </section>
</template>
