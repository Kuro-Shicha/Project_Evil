<script setup lang="ts">
import { Compass, Home, Lock, Maximize2, Minimize2, Sparkles, Swords } from 'lucide-vue-next'
import Phaser from 'phaser'
import { computed, nextTick, onMounted, onUnmounted, ref, watch } from 'vue'
import { WorldScene } from '../game/WorldScene'
import { useGameStore } from '../stores/gameStore'
import { EVENT_TYPE_META, NODE_TYPE_META, type NodeType } from '../types/game'

const store = useGameStore()
const containerRef = ref<HTMLDivElement | null>(null)
const expanded = ref(false)

let game: Phaser.Game | null = null
let scene: WorldScene | null = null
let resizeObserver: ResizeObserver | null = null

const currentNode = computed(() => store.snapshot?.current_node ?? null)
const canMove = computed(() => store.snapshot?.can_move ?? true)
const moveLockReason = computed(() => store.snapshot?.move_lock_reason ?? null)
const aliveEnemyCount = computed(
  () => (store.snapshot?.node_enemies ?? []).filter((e) => e.is_alive).length,
)

function nodeIcon(type: NodeType) {
  if (type === 'town') return Home
  if (type === 'combat') return Swords
  return Sparkles
}

function syncCanvasSize() {
  if (!containerRef.value || !game || !scene) return
  const dpr = Math.min(window.devicePixelRatio || 1, 2)
  const w = Math.max(300, Math.floor(containerRef.value.clientWidth))
  const h = Math.max(170, Math.floor(containerRef.value.clientHeight))
  game.scale.resize(Math.round(w * dpr), Math.round(h * dpr))
  if (game.canvas) {
    game.canvas.style.width = `${w}px`
    game.canvas.style.height = `${h}px`
  }
  scene.setViewport(w, h, dpr)
}

function toggleExpand() {
  expanded.value = !expanded.value
  nextTick(() => syncCanvasSize())
}

onMounted(() => {
  if (!containerRef.value) return
  const dpr = Math.min(window.devicePixelRatio || 1, 2)
  const w = Math.max(300, Math.floor(containerRef.value.clientWidth))
  const h = Math.max(170, Math.floor(containerRef.value.clientHeight))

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
  <section class="crpg-panel flex shrink-0 flex-col overflow-hidden">
    <!-- 顶部疆域铭牌条 -->
    <div
      class="flex items-center justify-between gap-2 border-b border-[#e0ceb1]/12 bg-[#110f0d] px-3.5 py-2"
    >
      <div class="flex min-w-0 items-center gap-2">
        <span class="crpg-kicker">地图</span>
        <template v-if="currentNode">
          <span class="text-[#665d52]">·</span>
          <span
            class="inline-flex items-center gap-1 border px-2 py-0.5 text-[10.5px] font-medium"
            :class="NODE_TYPE_META[currentNode.node_type].badgeClass"
          >
            <component :is="nodeIcon(currentNode.node_type)" class="h-3 w-3" />
            {{ NODE_TYPE_META[currentNode.node_type].label }}
          </span>
          <span class="font-serif-rpg truncate text-sm font-bold text-[#f0e5d1]">
            {{ currentNode.node_name }}
          </span>
        </template>
      </div>

      <div class="flex shrink-0 items-center gap-2">
        <span
          v-if="currentNode?.active_event"
          class="hidden border px-2 py-0.5 text-[10.5px] font-medium sm:inline-flex"
          :class="
            currentNode.event_resolved
              ? 'border-[#e0ceb1]/14 bg-[#14120f] text-[#7c7265]'
              : EVENT_TYPE_META[currentNode.active_event.event_type].badgeClass
          "
        >
          {{ currentNode.active_event.title }} · {{ currentNode.event_resolved ? '已结束' : '进行中' }}
        </span>
        <span
          v-if="aliveEnemyCount > 0"
          class="border border-[#c2414b]/50 bg-[#2a1316] px-2 py-0.5 text-[10.5px] font-semibold text-[#f3a8ae]"
        >
          敌人 ×{{ aliveEnemyCount }}
        </span>
        <span
          v-if="currentNode"
          class="font-mono-rpg border border-[#e0ceb1]/12 bg-[#0b0a08] px-2 py-0.5 text-[10.5px] text-[#9a8f80]"
        >
          难度 +{{ currentNode.difficulty }}
        </span>
        <button
          type="button"
          :title="expanded ? '收起地图' : '展开地图'"
          class="crpg-btn-ghost p-1 text-[#9a8f80]"
          @click="toggleExpand"
        >
          <Minimize2 v-if="expanded" class="h-3.5 w-3.5" />
          <Maximize2 v-else class="h-3.5 w-3.5" />
        </button>
      </div>
    </div>

    <!-- Phaser 3 超清画布区 -->
    <div
      class="relative w-full transition-[height] duration-200"
      :class="expanded ? 'h-[310px] xl:h-[340px]' : 'h-[210px] xl:h-[236px]'"
    >
      <div ref="containerRef" class="h-full w-full" />

      <!-- 左下角通行状态印记 -->
      <div class="pointer-events-none absolute bottom-2.5 left-3">
        <span
          v-if="!canMove && moveLockReason"
          class="inline-flex items-center gap-1.5 border border-[#c59f60]/45 bg-[#12100d]/92 px-2.5 py-1 text-[11px] text-[#e5c78e]"
        >
          <Lock class="h-3 w-3 text-[#c59f60]" />
          {{ moveLockReason }}
        </span>
        <span
          v-else
          class="inline-flex items-center gap-1.5 border border-[#e0ceb1]/12 bg-[#0e0c0a]/88 px-2.5 py-1 text-[11px] text-[#9a8f80]"
        >
          <Compass class="h-3 w-3 text-[#c59f60]" />
          点击高亮节点移动
        </span>
      </div>
    </div>
  </section>
</template>
