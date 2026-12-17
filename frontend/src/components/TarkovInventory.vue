<script lang="ts">
// 模块级单例按键守卫，避免主面板与战利品弹窗同时挂载时按 R 触发两次翻转
let keyListenerCount = 0
let keyHandler: ((e: KeyboardEvent) => void) | null = null
</script>

<script setup lang="ts">
import { Backpack, LayoutGrid, RotateCw, Sparkles, Trash2 } from 'lucide-vue-next'
import { computed, onMounted, onUnmounted, ref, watch } from 'vue'
import PixelIcon from './PixelIcon.vue'
import { useGameStore } from '../stores/gameStore'
import { RARITY_META, type PlacedItem } from '../types/game'
import { formatMods } from '../utils/gameFormat'
import {
  RARITY_CELL_STYLES,
  RARITY_PIXEL_BADGE,
  buildPolyominoCells,
  computeIconBox,
  getItemRotation,
  getNormalizedShape,
  getShapeCells,
  isRotateKeyEvent,
  registerInventoryGridResolver,
  resolveInventoryDropCell,
  rotateShape,
  type PolyominoCell,
} from '../utils/inventoryGrid'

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
const gridWrapRef = ref<HTMLElement | null>(null)
const gridElRef = ref<HTMLElement | null>(null)
const hoverCell = ref<{ x: number; y: number } | null>(null)
const inspectedItemId = ref<string | null>(null)
const hoveredItemId = ref<string | null>(null)
let suppressNextClick = false
let unregisterGridResolver: (() => void) | null = null
let activePointerCleanup: (() => void) | null = null

// Windows 右键风格浮层菜单状态（点击或右键物品弹出，点击空白处或按 Esc 自动收起）
const contextMenu = ref<{
  itemId: string
  x: number
  y: number
} | null>(null)

const contextMenuItem = computed(() =>
  contextMenu.value
    ? placedItems.value.find((p) => p.item.item_id === contextMenu.value?.itemId) ?? null
    : null,
)

function isUsableItem(placed: PlacedItem): boolean {
  const it = placed.item
  return (
    it.item_type === 'consumable' ||
    it.item_type === 'key' ||
    (it.heal_hp ?? 0) > 0 ||
    (it.heal_mp ?? 0) > 0
  )
}

function openContextMenu(e: MouseEvent, placed: PlacedItem) {
  if (suppressNextClick && e.type === 'click') {
    suppressNextClick = false
    return
  }
  e.preventDefault()
  e.stopPropagation()
  inspectedItemId.value = placed.item.item_id
  const menuW = 240
  const menuH = 260
  const x = Math.min(e.clientX + 6, Math.max(8, window.innerWidth - menuW - 8))
  const y = Math.min(e.clientY + 6, Math.max(8, window.innerHeight - menuH - 8))
  contextMenu.value = { itemId: placed.item.item_id, x, y }
}

function closeContextMenu() {
  contextMenu.value = null
}

function handleGlobalClick() {
  if (contextMenu.value) closeContextMenu()
}

function handleGlobalKeyDown(e: KeyboardEvent) {
  if (e.key === 'Escape' && contextMenu.value) {
    closeContextMenu()
    return
  }
  if (!store.draggingItem && !e.repeat && isRotateKeyEvent(e)) {
    const targetId = hoveredItemId.value ?? contextMenu.value?.itemId ?? null
    if (!targetId) return
    const target = placedItems.value.find((p) => p.item.item_id === targetId)
    if (!target) return
    e.preventDefault()
    void store.rotatePlacedItem(target.item.item_id, target.x, target.y, getItemRotation(target))
  }
}

const inv = computed(() => store.snapshot?.player?.inventory ?? null)
const cols = computed(() => inv.value?.cols ?? 6)
const rows = computed(() => inv.value?.rows ?? 5)
const placedItems = computed(() => inv.value?.items ?? [])

const inspectedItem = computed(
  () => placedItems.value.find((p) => p.item.item_id === inspectedItemId.value) ?? null,
)

const usedCells = computed(() =>
  placedItems.value.reduce((acc, p) => acc + getShapeCells(p.item, getItemRotation(p)).length, 0),
)
const totalCells = computed(() => cols.value * rows.value)

function getPlacedShapeMatrix(p: PlacedItem): number[][] {
  return rotateShape(getNormalizedShape(p.item), getItemRotation(p))
}

function placedIconBox(p: PlacedItem) {
  const mat = getPlacedShapeMatrix(p)
  return computeIconBox(p.x, p.y, mat[0]?.length ?? 1, mat.length, props.cellSize)
}

function getPlacedCells(p: PlacedItem): PolyominoCell[] {
  return buildPolyominoCells(getPlacedShapeMatrix(p), p.x, p.y)
}

function canPlaceCellsAt(
  x: number,
  y: number,
  cells: Array<{ dx: number; dy: number }>,
  ignoreId?: string,
): boolean {
  if (cells.length === 0) return false
  const occupied = new Set<string>()
  for (const p of placedItems.value) {
    if (ignoreId && p.item.item_id === ignoreId) continue
    for (const c of getShapeCells(p.item, getItemRotation(p))) {
      occupied.add(`${p.x + c.dx},${p.y + c.dy}`)
    }
  }
  for (const c of cells) {
    const gx = x + c.dx
    const gy = y + c.dy
    if (gx < 0 || gy < 0 || gx >= cols.value || gy >= rows.value) return false
    if (occupied.has(`${gx},${gy}`)) return false
  }
  return true
}

const previewInfo = computed(() => {
  const drag = store.draggingItem
  const cell = hoverCell.value
  if (!drag || !cell) return null

  const cells = getShapeCells(drag.item, drag.rotation)
  const ignoreId = drag.source === 'inventory' ? drag.item.item_id : undefined
  const valid = canPlaceCellsAt(cell.x, cell.y, cells, ignoreId)
  const cellKeys = new Set(cells.map((c) => `${cell.x + c.dx},${cell.y + c.dy}`))
  return { cellKeys, valid }
})

function isPreviewCell(cx: number, cy: number): 'valid' | 'invalid' | null {
  const info = previewInfo.value
  if (!info) return null
  if (info.cellKeys.has(`${cx},${cy}`)) {
    return info.valid ? 'valid' : 'invalid'
  }
  return null
}

function resolveCellAtPoint(clientX: number, clientY: number): { x: number; y: number } | null {
  const wrapEl = gridWrapRef.value
  const gridEl = gridElRef.value
  if (!wrapEl || !gridEl) return null
  const hitEl = document.elementFromPoint(clientX, clientY)
  if (!hitEl || !wrapEl.contains(hitEl)) return null
  const rect = gridEl.getBoundingClientRect()
  const cx = Math.floor((clientX - rect.left) / props.cellSize)
  const cy = Math.floor((clientY - rect.top) / props.cellSize)
  if (cx < 0 || cy < 0 || cx >= cols.value || cy >= rows.value) return null
  return { x: cx, y: cy }
}

watch(
  () =>
    store.draggingItem
      ? `${store.draggingItem.pointerX},${store.draggingItem.pointerY},${store.draggingItem.rotation}`
      : null,
  () => {
    const drag = store.draggingItem
    if (!drag) {
      hoverCell.value = null
      return
    }
    hoverCell.value = resolveCellAtPoint(drag.pointerX, drag.pointerY)
  },
)

function cleanupPointerDrag() {
  if (activePointerCleanup) {
    activePointerCleanup()
    activePointerCleanup = null
  }
}

function handleItemPointerDown(e: PointerEvent, placed: PlacedItem) {
  if (e.button !== 0) return
  cleanupPointerDrag()

  const startX = e.clientX
  const startY = e.clientY
  const rot = getItemRotation(placed)
  let started = false

  const onPointerMove = (moveEvt: PointerEvent) => {
    if (!started) {
      if (Math.hypot(moveEvt.clientX - startX, moveEvt.clientY - startY) < 4) return
      started = true
      if (document.activeElement instanceof HTMLElement) {
        document.activeElement.blur()
      }
      document.body.style.userSelect = 'none'
      closeContextMenu()
      inspectedItemId.value = placed.item.item_id
      store.setDragging({
        source: 'inventory',
        item: placed.item,
        rotation: rot,
        rotated: rot % 2 === 1,
        pointerX: moveEvt.clientX,
        pointerY: moveEvt.clientY,
        cellSize: props.cellSize,
      })
      return
    }
    if (!store.draggingItem) {
      cleanupPointerDrag()
      return
    }
    store.updateDraggingPointer(moveEvt.clientX, moveEvt.clientY)
  }

  const finishDrag = (endEvt: PointerEvent, cancelled: boolean) => {
    cleanupPointerDrag()
    if (!started) return
    suppressNextClick = true
    window.setTimeout(() => {
      suppressNextClick = false
    }, 0)
    hoverCell.value = null
    if (cancelled || !store.draggingItem) {
      store.setDragging(null)
      return
    }
    const targetCell = resolveInventoryDropCell(endEvt.clientX, endEvt.clientY)
    if (targetCell) {
      void store.dropItemToGrid(targetCell.x, targetCell.y)
    } else {
      store.setDragging(null)
    }
  }

  const onPointerUp = (upEvt: PointerEvent) => finishDrag(upEvt, false)
  const onPointerCancel = (cancelEvt: PointerEvent) => finishDrag(cancelEvt, true)

  window.addEventListener('pointermove', onPointerMove)
  window.addEventListener('pointerup', onPointerUp)
  window.addEventListener('pointercancel', onPointerCancel)
  activePointerCleanup = () => {
    document.body.style.userSelect = ''
    window.removeEventListener('pointermove', onPointerMove)
    window.removeEventListener('pointerup', onPointerUp)
    window.removeEventListener('pointercancel', onPointerCancel)
  }
}

onMounted(() => {
  unregisterGridResolver = registerInventoryGridResolver(resolveCellAtPoint)
  window.addEventListener('click', handleGlobalClick)
  window.addEventListener('keydown', handleGlobalKeyDown)
  if (keyListenerCount === 0) {
    keyHandler = (e: KeyboardEvent) => {
      if (!store.draggingItem) return
      if (e.key === 'Escape') {
        e.preventDefault()
        store.setDragging(null)
        return
      }
      if (
        !e.repeat &&
        !e.ctrlKey &&
        !e.metaKey &&
        !e.altKey &&
        (e.key === 'r' || e.key === 'R' || e.code === 'KeyR')
      ) {
        e.preventDefault()
        store.toggleDraggingRotate()
      }
    }
    window.addEventListener('keydown', keyHandler)
  }
  keyListenerCount += 1
})

onUnmounted(() => {
  cleanupPointerDrag()
  if (unregisterGridResolver) {
    unregisterGridResolver()
    unregisterGridResolver = null
  }
  window.removeEventListener('click', handleGlobalClick)
  window.removeEventListener('keydown', handleGlobalKeyDown)
  keyListenerCount = Math.max(0, keyListenerCount - 1)
  if (keyListenerCount === 0 && keyHandler) {
    window.removeEventListener('keydown', keyHandler)
    keyHandler = null
  }
})
</script>

<template>
  <div class="space-y-2.5">
    <!-- 格位容量抬头 -->
    <div class="flex items-center justify-between">
      <span class="flex items-center gap-1.5 text-xs font-bold text-[#1a1c2c]">
        <Backpack class="h-3.5 w-3.5 text-[#ff004d]" />
        物品栏 ({{ cols }}×{{ rows }})
        <span class="font-mono-rpg text-[11px] font-normal text-[#1a1c2c]/60">
          [已占 {{ usedCells }}/{{ totalCells }} 格]
        </span>
      </span>
      <span class="flex items-center gap-2">
        <span class="hidden text-[10.5px] text-[#1a1c2c]/60 sm:inline">异形嵌合 · 拖拽移动 · 按 R 旋转</span>
        <button
          type="button"
          :disabled="placedItems.length < 2 || store.isStreaming"
          title="按占格数自动重新装箱"
          class="inline-flex items-center gap-1 border-2 border-[#1a1c2c] bg-white px-2 py-0.5 text-[10.5px] font-bold text-[#1a1c2c] shadow-[2px_2px_0_#1a1c2c] hover:bg-[#29adff] hover:text-white active:translate-x-[2px] active:translate-y-[2px] active:shadow-none disabled:cursor-not-allowed disabled:opacity-50"
          @click="store.sortInventoryGrid()"
        >
          <LayoutGrid class="h-3 w-3" />
          一键整理
        </button>
      </span>
    </div>

    <div
      v-if="store.inventoryError"
      class="border-2 border-[#ff004d] bg-white px-2.5 py-1.5 text-[11px] font-bold text-[#ff004d]"
    >
      {{ store.inventoryError }}
    </div>

    <div
      class="flex flex-col items-center gap-3"
      :class="props.showInspector ? 'xl:flex-row xl:items-start' : ''"
    >
      <!-- 二维格子容器 -->
      <div
        ref="gridWrapRef"
        class="relative shrink-0 select-none overflow-hidden border-4 border-[#1a1c2c] bg-[#f4f4f4]"
        :style="{
          width: `${cols * props.cellSize + 8}px`,
          height: `${rows * props.cellSize + 8}px`,
        }"
      >
        <!-- 底层经纬网格（空缺凹槽直接可接收拖拽落点） -->
        <div
          ref="gridElRef"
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
              class="border border-[#1a1c2c]/10"
              :class="{
                'bg-[#00e436] border-[#1a1c2c]': isPreviewCell(x - 1, y - 1) === 'valid',
                'bg-[#ff004d] border-[#1a1c2c]': isPreviewCell(x - 1, y - 1) === 'invalid',
              }"
            />
          </template>
        </div>

        <!-- 异形多格器物渲染层：仅在实占格渲染连通轮廓，空缺格完全透明穿透 -->
        <template v-for="placed in placedItems" :key="placed.item.item_id">
          <div
            v-for="cell in getPlacedCells(placed)"
            :key="`${placed.item.item_id}-${cell.dx}-${cell.dy}`"
            class="touch-none absolute z-10 cursor-grab active:cursor-grabbing"
            :class="[
              store.draggingItem?.item.item_id === placed.item.item_id
                ? 'opacity-30 pointer-events-none'
                : '',
              hoveredItemId === placed.item.item_id || inspectedItemId === placed.item.item_id
                ? 'shadow-[inset_0_0_0_2px_#ffec27]'
                : '',
            ]"
            :style="{
              left: `${cell.gx * props.cellSize}px`,
              top: `${cell.gy * props.cellSize}px`,
              width: `${props.cellSize}px`,
              height: `${props.cellSize}px`,
              backgroundColor: RARITY_CELL_STYLES[placed.item.rarity].fill,
              color: RARITY_CELL_STYLES[placed.item.rarity].text,
              borderTop: cell.hasTop
                ? '1px solid rgba(26,28,44,0.15)'
                : `2px solid ${RARITY_CELL_STYLES[placed.item.rarity].border}`,
              borderRight: cell.hasRight
                ? '1px solid rgba(26,28,44,0.15)'
                : `2px solid ${RARITY_CELL_STYLES[placed.item.rarity].border}`,
              borderBottom: cell.hasBottom
                ? '1px solid rgba(26,28,44,0.15)'
                : `2px solid ${RARITY_CELL_STYLES[placed.item.rarity].border}`,
              borderLeft: cell.hasLeft
                ? '1px solid rgba(26,28,44,0.15)'
                : `2px solid ${RARITY_CELL_STYLES[placed.item.rarity].border}`,
            }"
            @mouseenter="
              () => {
                hoveredItemId = placed.item.item_id
                inspectedItemId = placed.item.item_id
              }
            "
            @mouseleave="hoveredItemId = hoveredItemId === placed.item.item_id ? null : hoveredItemId"
            @click="openContextMenu($event, placed)"
            @contextmenu="openContextMenu($event, placed)"
            @pointerdown="handleItemPointerDown($event, placed)"
          >
            <span
              v-if="cell.isLabelCell"
              class="font-serif-rpg pointer-events-none absolute inset-x-0.5 top-0.5 truncate font-bold leading-tight"
              :class="props.compact ? 'text-[9.5px]' : 'text-[10.5px]'"
            >
              {{ placed.item.name }}
            </span>
          </div>
        </template>

        <!-- 8-bit 像素图标层：居中覆盖物品外接框，不拦截拖拽 -->
        <div
          v-for="placed in placedItems"
          :key="`icon-${placed.item.item_id}`"
          class="pointer-events-none absolute z-20 flex items-center justify-center pt-2.5"
          :class="
            store.draggingItem?.item.item_id === placed.item.item_id ? 'opacity-30' : ''
          "
          :style="{
            left: `${placedIconBox(placed).left}px`,
            top: `${placedIconBox(placed).top}px`,
            width: `${placedIconBox(placed).width}px`,
            height: `${placedIconBox(placed).height}px`,
          }"
        >
          <PixelIcon :icon="placed.item.icon" :size="placedIconBox(placed).size" />
        </div>
      </div>

      <!-- 物品详情与快捷操作面板（悬停或点击即时预览） -->
      <div
        v-if="props.showInspector"
        class="crpg-inset flex min-h-[120px] w-full flex-col justify-between p-2.5 xl:h-[180px] xl:w-[172px] xl:shrink-0"
      >
        <template v-if="inspectedItem">
          <div class="space-y-1.5">
            <div class="flex flex-wrap items-center justify-between gap-1">
              <span class="flex min-w-0 items-center gap-1.5">
                <PixelIcon :icon="inspectedItem.item.icon" :size="24" class="shrink-0" />
                <span class="font-serif-rpg truncate text-sm font-bold text-[#1a1c2c]">
                  {{ inspectedItem.item.name }}
                </span>
              </span>
              <span
                class="px-1.5 py-0.5 text-[10px] font-bold"
                :class="RARITY_PIXEL_BADGE[inspectedItem.item.rarity]"
              >
                {{ RARITY_META[inspectedItem.item.rarity].label }}
              </span>
            </div>
            <p class="line-clamp-3 text-[11px] leading-relaxed text-[#1a1c2c]/60">
              {{ inspectedItem.item.description || '暂无描述。' }}
            </p>
          </div>

          <div class="mt-2 space-y-1.5 border-t-2 border-[#1a1c2c]/20 pt-2">
            <div
              v-if="Object.keys(inspectedItem.item.modifiers).length > 0"
              class="font-mono-rpg inline-block bg-[#00e436] px-1 text-[10.5px] font-bold text-[#1a1c2c]"
            >
              效果：{{ formatMods(inspectedItem.item.modifiers) }}
            </div>
            <div class="font-mono-rpg flex items-center justify-between text-[10px] text-[#1a1c2c]/60">
              <span>占 {{ getShapeCells(inspectedItem.item, getItemRotation(inspectedItem)).length }} 格</span>
              <span>点击物品弹出操作菜单</span>
            </div>
          </div>
        </template>

        <div
          v-else
          class="flex h-full flex-col items-center justify-center py-6 text-center text-xs text-[#1a1c2c]/45"
        >
          <span>悬停查看详情</span>
          <span class="mt-0.5 text-[11px] text-[#1a1c2c]/45">点击或右键物品展开操作菜单</span>
        </div>
      </div>
    </div>

    <!-- Windows 右键风格浮层操作菜单 -->
    <Teleport to="body">
      <div
        v-if="contextMenu && contextMenuItem"
        class="fixed z-[80] w-[236px] border-4 border-[#1a1c2c] bg-white py-1 shadow-[4px_4px_0_#1a1c2c]"
        :style="{ left: `${contextMenu.x}px`, top: `${contextMenu.y}px` }"
        @click.stop
        @contextmenu.prevent
      >
        <div class="space-y-1.5 border-b-2 border-[#1a1c2c]/20 px-3 py-2">
          <div class="flex items-center justify-between gap-2">
            <span class="flex min-w-0 items-center gap-1.5">
              <PixelIcon :icon="contextMenuItem.item.icon" :size="20" class="shrink-0" />
              <span class="font-serif-rpg truncate text-xs font-bold text-[#1a1c2c]">
                {{ contextMenuItem.item.name }}
              </span>
            </span>
            <span
              class="shrink-0 px-1.5 py-0.5 text-[9.5px] font-bold"
              :class="RARITY_PIXEL_BADGE[contextMenuItem.item.rarity]"
            >
              {{ RARITY_META[contextMenuItem.item.rarity].label }}
            </span>
          </div>
          <p class="text-[11px] leading-relaxed text-[#1a1c2c]/60">
            {{ contextMenuItem.item.description || '暂无描述。' }}
          </p>
          <div
            v-if="Object.keys(contextMenuItem.item.modifiers).length > 0"
            class="font-mono-rpg inline-block bg-[#00e436] px-1 text-[10.5px] font-bold text-[#1a1c2c]"
          >
            加成：{{ formatMods(contextMenuItem.item.modifiers) }}
          </div>
          <div
            v-if="(contextMenuItem.item.heal_hp ?? 0) > 0 || (contextMenuItem.item.heal_mp ?? 0) > 0"
            class="font-mono-rpg inline-block bg-[#29adff] px-1 text-[10.5px] font-bold text-[#1a1c2c]"
          >
            恢复：
            <span v-if="(contextMenuItem.item.heal_hp ?? 0) > 0">HP +{{ contextMenuItem.item.heal_hp }} </span>
            <span v-if="(contextMenuItem.item.heal_mp ?? 0) > 0">MP +{{ contextMenuItem.item.heal_mp }}</span>
          </div>
          <div class="font-mono-rpg flex items-center justify-between text-[10px] text-[#1a1c2c]/60">
            <span>占 {{ getShapeCells(contextMenuItem.item, getItemRotation(contextMenuItem)).length }} 格</span>
            <span>位置 ({{ contextMenuItem.x + 1 }}, {{ contextMenuItem.y + 1 }})</span>
          </div>
        </div>

        <button
          v-if="isUsableItem(contextMenuItem)"
          type="button"
          class="flex w-full items-center gap-2 px-3 py-1.5 text-left text-xs font-bold text-[#1a1c2c] hover:bg-[#00e436]"
          @click="
            () => {
              const id = contextMenuItem!.item.item_id
              closeContextMenu()
              store.useItem(id)
            }
          "
        >
          <Sparkles class="h-3.5 w-3.5 text-[#1a1c2c]" />
          使用物品
        </button>

        <button
          type="button"
          class="flex w-full items-center gap-2 px-3 py-1.5 text-left text-xs font-bold text-[#1a1c2c] hover:bg-[#ffec27]"
          @click="
            () => {
              const cur = contextMenuItem!
              closeContextMenu()
              store.rotatePlacedItem(cur.item.item_id, cur.x, cur.y, getItemRotation(cur))
            }
          "
        >
          <RotateCw class="h-3.5 w-3.5 text-[#1a1c2c]" />
          顺时针旋转 90°
        </button>

        <div class="my-1 border-t-2 border-[#1a1c2c]/20" />

        <button
          type="button"
          class="group flex w-full items-center gap-2 px-3 py-1.5 text-left text-xs font-bold text-[#ff004d] hover:bg-[#ff004d] hover:text-white"
          @click="
            () => {
              const id = contextMenuItem!.item.item_id
              closeContextMenu()
              if (inspectedItemId === id) inspectedItemId = null
              store.deleteItem(id)
            }
          "
        >
          <Trash2 class="h-3.5 w-3.5 text-[#ff004d] group-hover:text-white" />
          丢弃物品
        </button>
      </div>
    </Teleport>
  </div>
</template>
