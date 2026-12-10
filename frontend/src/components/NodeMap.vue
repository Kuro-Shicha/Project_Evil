<script setup lang="ts">
import { ArrowLeft, Compass, Cpu, Flag, Home, Lock, Skull, Sparkles, Swords } from 'lucide-vue-next'
import { computed } from 'vue'
import { useGameStore } from '../stores/gameStore'
import { NODE_TYPE_META, type NodeSummary, type NodeType } from '../types/game'

const store = useGameStore()

const currentNode = computed(() => store.snapshot?.current_node ?? null)
const canMove = computed(() => store.snapshot?.can_move ?? true)
const moveLockReason = computed(() => store.snapshot?.move_lock_reason ?? null)
const worldMeta = computed(() => store.snapshot?.world_meta ?? null)
const neighbors = computed(() => store.snapshot?.neighbors ?? [])
const allNodes = computed(() => store.snapshot?.all_nodes ?? [])
const enemies = computed(() => store.snapshot?.node_enemies ?? [])

const neighborIds = computed(() => new Set(neighbors.value.map((n) => n.node_id)))

interface LayoutNode extends NodeSummary {
  x: number
  y: number
}

// 按 BFS 层级自动排布任意数量的图节点（适配 3~50 节点）
const graphLayout = computed(() => {
  const nodes = allNodes.value
  if (nodes.length === 0) return { nodes: [] as LayoutNode[], edges: [] as Array<{ a: LayoutNode; b: LayoutNode; active: boolean }> }

  const nodeMap = new Map(nodes.map((n) => [n.node_id, n]))
  const rootId = nodes.find((n) => n.visited)?.node_id ?? nodes[0].node_id

  const depth = new Map<string, number>()
  const queue: string[] = [rootId]
  depth.set(rootId, 0)

  while (queue.length > 0) {
    const cur = queue.shift()!
    const d = depth.get(cur) ?? 0
    for (const nb of nodeMap.get(cur)?.neighbor_nodes ?? []) {
      if (nodeMap.has(nb) && !depth.has(nb)) {
        depth.set(nb, d + 1)
        queue.push(nb)
      }
    }
  }

  // 兜底未在 BFS 中触达的节点
  for (const n of nodes) {
    if (!depth.has(n.node_id)) depth.set(n.node_id, 0)
  }

  const layers = new Map<number, NodeSummary[]>()
  for (const n of nodes) {
    const d = depth.get(n.node_id) ?? 0
    if (!layers.has(d)) layers.set(d, [])
    layers.get(d)!.push(n)
  }

  const maxLayer = Math.max(...layers.keys(), 1)
  const width = 680
  const height = 132
  const padX = 64
  const padY = 30

  const layoutNodes: LayoutNode[] = []
  const layoutMap = new Map<string, LayoutNode>()

  for (const [layerIdx, layerList] of layers.entries()) {
    const x =
      maxLayer === 0
        ? width / 2
        : padX + (layerIdx / maxLayer) * (width - padX * 2)
    layerList.forEach((n, i) => {
      const y =
        layerList.length === 1
          ? height / 2
          : padY + (i / (layerList.length - 1)) * (height - padY * 2)
      const ln: LayoutNode = { ...n, x, y }
      layoutNodes.push(ln)
      layoutMap.set(n.node_id, ln)
    })
  }

  const seenEdges = new Set<string>()
  const edges: Array<{ a: LayoutNode; b: LayoutNode; active: boolean }> = []
  const curId = currentNode.value?.node_id

  for (const a of layoutNodes) {
    for (const nbId of a.neighbor_nodes) {
      const b = layoutMap.get(nbId)
      if (!b) continue
      const key = [a.node_id, b.node_id].sort().join('--')
      if (seenEdges.has(key)) continue
      seenEdges.add(key)
      const active =
        (a.node_id === curId && neighborIds.value.has(b.node_id)) ||
        (b.node_id === curId && neighborIds.value.has(a.node_id))
      edges.push({ a, b, active })
    }
  }

  return { nodes: layoutNodes, edges }
})

function nodeIcon(type: NodeType) {
  if (type === 'town') return Home
  if (type === 'combat') return Swords
  return Sparkles
}

function handleNodeClick(node: LayoutNode) {
  if (store.isStreaming || !canMove.value) return
  if (node.node_id === currentNode.value?.node_id) return
  if (!neighborIds.value.has(node.node_id)) return
  store.sendAction(`前往${node.node_name}`)
}
</script>

<template>
  <section
    v-if="currentNode"
    class="rounded-2xl border border-stone-800/90 bg-stone-950/80 p-4 backdrop-blur-md"
  >
    <!-- 顶栏：世界剧本标题 / 目标 / 新建角色与换剧本入口 -->
    <div class="mb-3 flex flex-wrap items-center justify-between gap-2 border-b border-stone-800/80 pb-2.5">
      <div class="flex flex-wrap items-center gap-2 text-xs">
        <span class="rounded-md border border-amber-500/40 bg-amber-500/10 px-2 py-0.5 font-medium text-amber-300">
          {{ worldMeta?.genre || '暗黑奇幻' }}
        </span>
        <span class="font-serif-rpg text-sm font-semibold text-stone-100">
          《{{ worldMeta?.title || '未知世界' }}》
        </span>
        <span
          v-if="worldMeta?.goal"
          class="hidden items-center gap-1 text-stone-400 xl:inline-flex"
        >
          <Flag class="h-3.5 w-3.5 text-amber-400/80" />
          {{ worldMeta.goal }}
        </span>
      </div>

      <div class="flex items-center gap-2">
        <span
          v-if="store.activeLLM"
          class="hidden items-center gap-1 rounded-lg border border-emerald-500/35 bg-emerald-500/10 px-2.5 py-1 text-[11px] text-emerald-200 md:inline-flex"
        >
          <Cpu class="h-3 w-3" />
          {{ store.activeLLM.name }}
        </span>
        <button
          type="button"
          :disabled="store.isStreaming"
          class="inline-flex items-center gap-1.5 rounded-xl border border-amber-500/45 bg-amber-500/15 px-3 py-1 text-xs font-medium text-amber-200 transition hover:bg-amber-500/25 disabled:opacity-40"
          @click="store.backToHome()"
        >
          <ArrowLeft class="h-3.5 w-3.5" />
          返回主界面
        </button>
      </div>
    </div>

    <!-- 当前节点信息 -->
    <div class="flex flex-wrap items-center justify-between gap-2">
      <div class="flex flex-wrap items-center gap-2">
        <span
          class="inline-flex items-center gap-1 rounded-full border px-2.5 py-0.5 text-xs font-medium"
          :class="NODE_TYPE_META[currentNode.node_type].badgeClass"
        >
          <component :is="nodeIcon(currentNode.node_type)" class="h-3.5 w-3.5" />
          {{ NODE_TYPE_META[currentNode.node_type].label }}节点
        </span>
        <h1 class="font-serif-rpg text-base font-bold tracking-wide text-amber-100">
          {{ currentNode.node_name }}
        </h1>
        <span class="rounded bg-stone-900 px-2 py-0.5 font-mono text-[11px] text-stone-400">
          难度 +{{ currentNode.difficulty }}
        </span>
      </div>

      <span
        v-if="!canMove && moveLockReason"
        class="inline-flex items-center gap-1 rounded-lg border border-amber-500/40 bg-amber-500/15 px-2.5 py-1 text-[11px] text-amber-200"
      >
        <Lock class="h-3 w-3" />
        {{ moveLockReason }}
      </span>
      <span v-else class="flex items-center gap-1 text-[11px] text-stone-500">
        <Compass class="h-3.5 w-3.5 text-amber-400/70" />
        点击高亮相连节点可直接前往
      </span>
    </div>

    <!-- SVG 交互式冒险节点路线图 -->
    <div
      v-if="graphLayout.nodes.length > 0"
      class="mt-2.5 overflow-x-auto rounded-xl border border-stone-800/80 bg-[#0b0a0d] px-2 py-1"
    >
      <svg viewBox="0 0 680 132" class="h-[126px] w-full min-w-[520px] select-none">
        <!-- 节点连线 -->
        <line
          v-for="(edge, idx) in graphLayout.edges"
          :key="idx"
          :x1="edge.a.x"
          :y1="edge.a.y"
          :x2="edge.b.x"
          :y2="edge.b.y"
          :stroke="edge.active ? '#f59e0b' : '#44403c'"
          :stroke-width="edge.active ? 2.5 : 1.5"
          :stroke-dasharray="edge.active ? '' : '4 4'"
          :opacity="edge.active ? 0.9 : 0.65"
        />

        <!-- 节点圆点与标签 -->
        <g
          v-for="node in graphLayout.nodes"
          :key="node.node_id"
          :transform="`translate(${node.x}, ${node.y})`"
          :class="
            neighborIds.has(node.node_id) && !store.isStreaming
              ? 'cursor-pointer'
              : 'cursor-default'
          "
          @click="handleNodeClick(node)"
        >
          <!-- 当前节点脉冲外圈 -->
          <circle
            v-if="node.node_id === currentNode.node_id"
            r="17"
            fill="none"
            stroke="#fbbf24"
            stroke-width="2"
            opacity="0.7"
          >
            <animate attributeName="r" values="14;20;14" dur="2.2s" repeatCount="indefinite" />
            <animate attributeName="opacity" values="0.8;0.15;0.8" dur="2.2s" repeatCount="indefinite" />
          </circle>

          <!-- 可达相邻节点微光圈 -->
          <circle
            v-else-if="neighborIds.has(node.node_id)"
            r="15"
            fill="rgba(245,158,11,0.12)"
            stroke="#f59e0b"
            stroke-width="1.2"
            stroke-dasharray="3 2"
          />

          <!-- 主圆点 -->
          <circle
            r="11"
            :fill="node.visited || node.node_id === currentNode.node_id ? '#1c1917' : '#0f0e11'"
            :stroke="NODE_TYPE_META[node.node_type].color"
            :stroke-width="node.node_id === currentNode.node_id ? 3 : 2"
            :opacity="node.visited || neighborIds.has(node.node_id) ? 1 : 0.5"
          />

          <!-- 中心小点 -->
          <circle
            r="4"
            :fill="NODE_TYPE_META[node.node_type].color"
            :opacity="node.visited || neighborIds.has(node.node_id) ? 1 : 0.4"
          />

          <!-- 节点名称 -->
          <text
            y="24"
            text-anchor="middle"
            class="text-[11px] font-medium"
            :fill="
              node.node_id === currentNode.node_id
                ? '#fde68a'
                : neighborIds.has(node.node_id)
                  ? '#e7e5e4'
                  : '#78716c'
            "
          >
            {{ node.node_name }}
          </text>
        </g>
      </svg>
    </div>

    <!-- 战斗节点敌人血条区 -->
    <div v-if="enemies.length > 0" class="mt-3 grid gap-2 border-t border-stone-800/80 pt-3 sm:grid-cols-2">
      <div
        v-for="enemy in enemies"
        :key="enemy.entity_id"
        class="rounded-xl border px-3 py-2.5 transition"
        :class="
          enemy.is_alive
            ? 'border-rose-500/35 bg-rose-950/25'
            : 'border-stone-800 bg-stone-900/50 opacity-60'
        "
      >
        <div class="mb-1.5 flex items-center justify-between text-xs">
          <span class="flex items-center gap-1.5 font-semibold text-rose-200">
            <Skull v-if="!enemy.is_alive" class="h-3.5 w-3.5 text-stone-400" />
            <Swords v-else class="h-3.5 w-3.5 text-rose-400" />
            {{ enemy.name }}
            <span v-if="!enemy.is_alive" class="text-[11px] text-stone-400">（已阵亡）</span>
          </span>
          <span class="font-mono text-stone-200">{{ enemy.hp }} / {{ enemy.max_hp }}</span>
        </div>
        <div class="h-2 w-full overflow-hidden rounded-full bg-stone-900">
          <div
            class="h-full rounded-full bg-gradient-to-r from-red-700 to-rose-400 transition-all duration-500"
            :style="{ width: `${Math.max(0, (enemy.hp / enemy.max_hp) * 100)}%` }"
          />
        </div>
      </div>
    </div>
  </section>
</template>
