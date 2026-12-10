<script setup lang="ts">
import { Backpack, RotateCw, Trash2 } from 'lucide-vue-next'
import { computed, onMounted, onUnmounted, ref } from 'vue'
import { useGameStore } from '../stores/gameStore'
import { ATTR_LABELS, RARITY_META, type PlacedItem } from '../types/game'

const props = withDefaults(
  defineProps<{
    cellSize?: number
    compact?: boolean
  }>(),
  {
    cellSize: 42,
    compact: false,
  },
)

const store = useGameStore()
const hoverCell = ref<{ x: number; y: number } | null>(null)

const inv = computed(() => store.snapshot?.player?.inventory ?? null)
const cols = computed(() => inv.value?.cols ?? 6)
const rows = computed(() => inv.value?.rows ?? 5)
const placedItems = computed(() => inv.value?.items ?? [])

function effW(p: PlacedItem): number {
  return p.rotated ? p.item.height : p.item.width
}

function effH(p: PlacedItem): number {
  return p.rotated ? p.item.width : p.item.height
}

function canPlaceAt(x: number, y: number, w: number, h: number, ignoreId?: string): boolean {
  if (x < 0 || y < 0 || x + w > cols.value || y + h > rows.value) return false
  for (const p of placedItems.value) {
    if (ignoreId && p.item.item_id === ignoreId) continue
    const pw = effW(p)
    const ph = effH(p)
    const overlap = !(
      x + w <= p.x ||
      p.x + pw <= x ||
      y + h <= p.y ||
      p.y + ph <= y
    )
    if (overlap) return false
  }
  return true
}

const previewInfo = computed(() => {
  const drag = store.draggingItem
  const cell = hoverCell.value
  if (!drag || !cell) return null

  const w = drag.rotated ? drag.item.height : drag.item.width
  const h = drag.rotated ? drag.item.width : drag.item.height
  const ignoreId = drag.source === 'inventory' ? drag.item.item_id : undefined
  const valid = canPlaceAt(cell.x, cell.y, w, h, ignoreId)
  return { x: cell.x, y: cell.y, w, h, valid }
})

function isPreviewCell(cx: number, cy: number): 'valid' | 'invalid' | null {
  const info = previewInfo.value
  if (!info) return null
  if (cx >= info.x && cx < info.x + info.w && cy >= info.y && cy < info.y + info.h) {
    return info.valid ? 'valid' : 'invalid'
  }
  return null
}

function handleDragStart(e: DragEvent, placed: PlacedItem) {
  store.setDragging({
    source: 'inventory',
    item: placed.item,
    rotated: placed.rotated,
  })
  if (e.dataTransfer) {
    e.dataTransfer.effectAllowed = 'move'
    e.dataTransfer.setData('text/plain', placed.item.item_id)
  }
}

function handleDragEnd() {
  hoverCell.value = null
  store.setDragging(null)
}

function handleCellDragOver(e: DragEvent, cx: number, cy: number) {
  e.preventDefault()
  hoverCell.value = { x: cx, y: cy }
}

async function handleCellDrop(e: DragEvent, cx: number, cy: number) {
  e.preventDefault()
  hoverCell.value = null
  await store.dropItemToGrid(cx, cy)
}

function onKeyDown(e: KeyboardEvent) {
  if ((e.key === 'r' || e.key === 'R') && store.draggingItem) {
    e.preventDefault()
    store.toggleDraggingRotate()
  }
}

onMounted(() => window.addEventListener('keydown', onKeyDown))
onUnmounted(() => window.removeEventListener('keydown', onKeyDown))

function formatMods(mods: Record<string, number>): string {
  return Object.entries(mods)
    .map(([k, v]) => `${ATTR_LABELS[k] ?? k}${v > 0 ? `+${v}` : v}`)
    .join(' ')
}
</script>

<template>
  <div class="space-y-2">
    <div class="flex items-center justify-between">
      <span class="flex items-center gap-1.5 text-xs font-semibold text-stone-300">
        <Backpack class="h-3.5 w-3.5 text-amber-400" />
        物品栏 ({{ cols }}×{{ rows }})
      </span>
      <span class="text-[10px] text-stone-500">拖拽移动 · 按 R 旋转</span>
    </div>

    <div
      v-if="store.inventoryError"
      class="rounded-lg border border-rose-500/40 bg-rose-500/15 px-2.5 py-1 text-[11px] text-rose-200"
    >
      {{ store.inventoryError }}
    </div>

    <!-- 塔科夫二维格子容器 -->
    <div
      class="relative mx-auto select-none overflow-hidden rounded-xl border border-stone-700/90 bg-[#0b0a0d] shadow-inner"
      :style="{
        width: `${cols * props.cellSize}px`,
        height: `${rows * props.cellSize}px`,
      }"
      @dragleave.self="hoverCell = null"
    >
      <!-- 底层背景格子 -->
      <div
        class="grid"
        :style="{
          gridTemplateColumns: `repeat(${cols}, ${props.cellSize}px)`,
          gridTemplateRows: `repeat(${rows}, ${props.cellSize}px)`,
        }"
      >
        <template v-for="y in rows" :key="y">
          <div
            v-for="x in cols"
            :key="`${x}-${y}`"
            class="border border-stone-800/70 transition-colors"
            :class="{
              'bg-emerald-500/30 border-emerald-400/70': isPreviewCell(x - 1, y - 1) === 'valid',
              'bg-rose-500/35 border-rose-400/70': isPreviewCell(x - 1, y - 1) === 'invalid',
            }"
            @dragover="handleCellDragOver($event, x - 1, y - 1)"
            @drop="handleCellDrop($event, x - 1, y - 1)"
          />
        </template>
      </div>

      <!-- 已放置的物品层 -->
      <div
        v-for="placed in placedItems"
        :key="placed.item.item_id"
        draggable="true"
        :title="`${placed.item.name} (${effW(placed)}×${effH(placed)})\n${placed.item.description}\n${formatMods(placed.item.modifiers)}`"
        class="group absolute z-10 flex cursor-grab flex-col justify-between overflow-hidden rounded-lg border p-1.5 shadow-md transition active:cursor-grabbing"
        :class="[
          RARITY_META[placed.item.rarity].cardClass,
          store.draggingItem?.item.item_id === placed.item.item_id ? 'opacity-35 pointer-events-none' : '',
        ]"
        :style="{
          left: `${placed.x * props.cellSize + 2}px`,
          top: `${placed.y * props.cellSize + 2}px`,
          width: `${effW(placed) * props.cellSize - 4}px`,
          height: `${effH(placed) * props.cellSize - 4}px`,
        }"
        @dragstart="handleDragStart($event, placed)"
        @dragend="handleDragEnd"
        @dragover="handleCellDragOver($event, placed.x, placed.y)"
        @drop="handleCellDrop($event, placed.x, placed.y)"
      >
        <div class="flex items-start justify-between gap-0.5">
          <span
            class="truncate font-semibold leading-tight"
            :class="props.compact ? 'text-[10px]' : 'text-[11px]'"
          >
            {{ placed.item.name }}
          </span>
        </div>

        <div class="flex items-end justify-between gap-0.5">
          <span
            v-if="Object.keys(placed.item.modifiers).length > 0 && effW(placed) * effH(placed) >= 2"
            class="truncate font-mono text-[9px] text-emerald-300"
          >
            {{ formatMods(placed.item.modifiers) }}
          </span>
          <span class="font-mono text-[9px] opacity-60">
            {{ effW(placed) }}×{{ effH(placed) }}
          </span>
        </div>

        <!-- 悬停操作按钮：旋转 + 删除 -->
        <div
          class="absolute right-0.5 top-0.5 hidden items-center gap-0.5 rounded bg-black/75 p-0.5 group-hover:flex"
        >
          <button
            v-if="placed.item.width !== placed.item.height"
            type="button"
            title="旋转 90°"
            class="rounded p-0.5 text-stone-300 hover:bg-amber-500/30 hover:text-amber-200"
            @click.stop="
              store.rotatePlacedItem(placed.item.item_id, placed.x, placed.y, placed.rotated)
            "
          >
            <RotateCw class="h-3 w-3" />
          </button>
          <button
            type="button"
            title="删除物品"
            class="rounded p-0.5 text-stone-300 hover:bg-rose-500/30 hover:text-rose-200"
            @click.stop="store.deleteItem(placed.item.item_id)"
          >
            <Trash2 class="h-3 w-3" />
          </button>
        </div>
      </div>
    </div>
  </div>
</template>
