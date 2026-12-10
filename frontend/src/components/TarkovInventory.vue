<script lang="ts">
// 模块级单例按键守卫，避免主面板与战利品弹窗同时挂载时按 R 触发两次翻转
let keyListenerCount = 0
let keyHandler: ((e: KeyboardEvent) => void) | null = null
</script>

<script setup lang="ts">
import { Backpack, RotateCw, Trash2 } from 'lucide-vue-next'
import { computed, onMounted, onUnmounted, ref } from 'vue'
import { useGameStore } from '../stores/gameStore'
import { ATTR_LABELS, RARITY_META, type PlacedItem } from '../types/game'

const props = withDefaults(
  defineProps<{
    cellSize?: number
    compact?: boolean
    showInspector?: boolean
  }>(),
  {
    cellSize: 44,
    compact: false,
    showInspector: true,
  },
)

const store = useGameStore()
const hoverCell = ref<{ x: number; y: number } | null>(null)
const inspectedItem = ref<PlacedItem | null>(null)

const inv = computed(() => store.snapshot?.player?.inventory ?? null)
const cols = computed(() => inv.value?.cols ?? 6)
const rows = computed(() => inv.value?.rows ?? 5)
const placedItems = computed(() => inv.value?.items ?? [])

const usedCells = computed(() =>
  placedItems.value.reduce((acc, p) => acc + effW(p) * effH(p), 0),
)
const totalCells = computed(() => cols.value * rows.value)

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
  inspectedItem.value = placed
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

onMounted(() => {
  if (keyListenerCount === 0) {
    keyHandler = (e: KeyboardEvent) => {
      if ((e.key === 'r' || e.key === 'R') && store.draggingItem) {
        e.preventDefault()
        store.toggleDraggingRotate()
      }
    }
    window.addEventListener('keydown', keyHandler)
  }
  keyListenerCount += 1
})

onUnmounted(() => {
  keyListenerCount = Math.max(0, keyListenerCount - 1)
  if (keyListenerCount === 0 && keyHandler) {
    window.removeEventListener('keydown', keyHandler)
    keyHandler = null
  }
})

function formatMods(mods: Record<string, number>): string {
  return Object.entries(mods)
    .map(([k, v]) => `${ATTR_LABELS[k] ?? k}${v > 0 ? `+${v}` : v}`)
    .join(' · ')
}
</script>

<template>
  <div class="space-y-2.5">
    <!-- 格位容量抬头 -->
    <div class="flex items-center justify-between">
      <span class="flex items-center gap-1.5 text-xs font-semibold text-[#dfd6c7]">
        <Backpack class="h-3.5 w-3.5 text-[#c59f60]" />
        物品栏 ({{ cols }}×{{ rows }})
        <span class="font-mono-rpg text-[11px] font-normal text-[#9a8f80]">
          [已占 {{ usedCells }}/{{ totalCells }}]
        </span>
      </span>
      <span class="text-[10.5px] text-[#857b6e]">拖拽移动 · 按 R 旋转</span>
    </div>

    <div
      v-if="store.inventoryError"
      class="border border-[#c2414b]/50 bg-[#261215] px-2.5 py-1.5 text-[11px] text-[#f3b6bc]"
    >
      {{ store.inventoryError }}
    </div>

    <div
      class="flex flex-col items-center gap-3"
      :class="props.showInspector ? 'xl:flex-row xl:items-start' : ''"
    >
      <!-- 塔科夫二维格子容器 -->
      <div
        class="relative shrink-0 select-none overflow-hidden border border-[#c59f60]/30 bg-[#0a0907] shadow-[inset_0_2px_10px_rgba(0,0,0,0.85)]"
        :style="{
          width: `${cols * props.cellSize}px`,
          height: `${rows * props.cellSize}px`,
        }"
        @dragleave.self="hoverCell = null"
      >
        <!-- 底层经纬网格 -->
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
              class="border border-[#e0ceb1]/[0.07] transition-colors"
              :class="{
                'bg-[#45936c]/30 border-[#67b88f]/75': isPreviewCell(x - 1, y - 1) === 'valid',
                'bg-[#c2414b]/35 border-[#e06c75]/75': isPreviewCell(x - 1, y - 1) === 'invalid',
              }"
              @dragover="handleCellDragOver($event, x - 1, y - 1)"
              @drop="handleCellDrop($event, x - 1, y - 1)"
            />
          </template>
        </div>

        <!-- 已放置器物卡片 -->
        <div
          v-for="placed in placedItems"
          :key="placed.item.item_id"
          draggable="true"
          class="group absolute z-10 flex cursor-grab flex-col justify-between overflow-hidden border p-1.5 shadow-md transition hover:brightness-110 active:cursor-grabbing"
          :class="[
            RARITY_META[placed.item.rarity].cardClass,
            store.draggingItem?.item.item_id === placed.item.item_id
              ? 'opacity-35 pointer-events-none'
              : '',
            inspectedItem?.item.item_id === placed.item.item_id
              ? 'ring-1 ring-[#e5c78e]/70'
              : '',
          ]"
          :style="{
            left: `${placed.x * props.cellSize + 2}px`,
            top: `${placed.y * props.cellSize + 2}px`,
            width: `${effW(placed) * props.cellSize - 4}px`,
            height: `${effH(placed) * props.cellSize - 4}px`,
          }"
          @mouseenter="inspectedItem = placed"
          @click="inspectedItem = placed"
          @dragstart="handleDragStart($event, placed)"
          @dragend="handleDragEnd"
          @dragover="handleCellDragOver($event, placed.x, placed.y)"
          @drop="handleCellDrop($event, placed.x, placed.y)"
        >
          <div class="flex items-start justify-between gap-0.5">
            <span
              class="font-serif-rpg truncate font-bold leading-tight"
              :class="props.compact ? 'text-[10.5px]' : 'text-[11.5px]'"
            >
              {{ placed.item.name }}
            </span>
          </div>

          <div class="flex items-end justify-between gap-0.5">
            <span
              v-if="
                Object.keys(placed.item.modifiers).length > 0 && effW(placed) * effH(placed) >= 2
              "
              class="font-mono-rpg truncate text-[9px] text-[#98d8b7]"
            >
              {{ formatMods(placed.item.modifiers) }}
            </span>
            <span class="font-mono-rpg ml-auto text-[9px] opacity-65">
              {{ effW(placed) }}×{{ effH(placed) }}
            </span>
          </div>

          <!-- 悬停操作：转向 + 弃置 -->
          <div
            class="absolute right-0.5 top-0.5 hidden items-center gap-0.5 border border-[#e0ceb1]/15 bg-[#0c0b09]/90 p-0.5 group-hover:flex"
          >
            <button
              v-if="placed.item.width !== placed.item.height"
              type="button"
              title="旋转 90°"
              class="p-0.5 text-[#cfc5b4] hover:bg-[#c59f60]/25 hover:text-[#f3e5c8]"
              @click.stop="
                store.rotatePlacedItem(placed.item.item_id, placed.x, placed.y, placed.rotated)
              "
            >
              <RotateCw class="h-3 w-3" />
            </button>
            <button
              type="button"
              title="删除物品"
              class="p-0.5 text-[#cfc5b4] hover:bg-[#c2414b]/30 hover:text-[#f4b6bc]"
              @click.stop="
                () => {
                  if (inspectedItem?.item.item_id === placed.item.item_id) inspectedItem = null
                  store.deleteItem(placed.item.item_id)
                }
              "
            >
              <Trash2 class="h-3 w-3" />
            </button>
          </div>
        </div>
      </div>

      <!-- 物品详情面板（悬停或点击即时预览） -->
      <div
        v-if="props.showInspector"
        class="crpg-inset flex min-h-[110px] w-full flex-col justify-between p-2.5 xl:h-[180px] xl:w-[164px] xl:shrink-0"
      >
        <template v-if="inspectedItem">
          <div class="space-y-1.5">
            <div class="flex flex-wrap items-center justify-between gap-1.5">
              <span class="font-serif-rpg text-sm font-bold text-[#f0e5d1]">
                {{ inspectedItem.item.name }}
              </span>
              <span
                class="px-1.5 py-0.5 text-[10px] font-medium"
                :class="RARITY_META[inspectedItem.item.rarity].badgeClass"
              >
                {{ RARITY_META[inspectedItem.item.rarity].label }}
              </span>
            </div>
            <p class="text-xs leading-relaxed text-[#a89d8e]">
              {{ inspectedItem.item.description || '暂无描述。' }}
            </p>
          </div>

          <div class="mt-3 space-y-1.5 border-t border-[#e0ceb1]/10 pt-2">
            <div
              v-if="Object.keys(inspectedItem.item.modifiers).length > 0"
              class="font-mono-rpg text-[11px] text-[#98d8b7]"
            >
              效果：{{ formatMods(inspectedItem.item.modifiers) }}
            </div>
            <div class="font-mono-rpg flex items-center justify-between text-[10.5px] text-[#7c7265]">
              <span>尺寸 {{ effW(inspectedItem) }}×{{ effH(inspectedItem) }} 格</span>
              <span>位置 ({{ inspectedItem.x + 1 }}, {{ inspectedItem.y + 1 }})</span>
            </div>
          </div>
        </template>

        <div
          v-else
          class="flex h-full flex-col items-center justify-center py-6 text-center text-xs text-[#6e6559]"
        >
          <span>悬停或点击物品</span>
          <span class="mt-0.5 text-[11px] text-[#574f45]">查看详情与属性加成</span>
        </div>
      </div>
    </div>
  </div>
</template>
