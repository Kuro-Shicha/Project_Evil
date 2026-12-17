<script setup lang="ts">
import { PackageOpen, RotateCw, Trash2, X } from 'lucide-vue-next'
import { computed, onMounted, onUnmounted, reactive, ref, watch } from 'vue'
import PixelIcon from './PixelIcon.vue'
import { useGameStore } from '../stores/gameStore'
import {
  ATTR_LABELS,
  RARITY_META,
  type AttrKey,
  type Item,
} from '../types/game'
import { formatMods } from '../utils/gameFormat'
import {
  RARITY_CELL_STYLES,
  buildPolyominoCells,
  computeIconBox,
  getNormalizedShape,
  getShapeCells,
  isRotateKeyEvent,
  resolveInventoryDropCell,
  rotateShape,
  type PolyominoCell,
} from '../utils/inventoryGrid'
import TarkovInventory from './TarkovInventory.vue'

const store = useGameStore()

const LOOT_COLS = 6
const LOOT_ROWS = 5
const CELL_SIZE = 48

const pendingLoot = computed(() => store.snapshot?.player?.inventory?.pending_loot ?? [])
// 战斗击杀瞬间稍微延迟战利品弹窗，让 DiceRollStage 播完掷骰反馈；终局结算时不弹战利品避免 z-50 冲突
const lootDelayPending = ref(false)
let lootDelayTimer: number | null = null

watch(
  () => pendingLoot.value.length,
  (len, prevLen) => {
    if (lootDelayTimer !== null) {
      window.clearTimeout(lootDelayTimer)
      lootDelayTimer = null
    }
    if (len > 0 && (prevLen ?? 0) === 0 && store.combatViewOpen) {
      lootDelayPending.value = true
      lootDelayTimer = window.setTimeout(() => {
        lootDelayPending.value = false
        lootDelayTimer = null
      }, 950)
    } else if (len === 0) {
      lootDelayPending.value = false
    }
  },
)

const isOpen = computed(
  () =>
    store.activeView === 'play' &&
    !store.isGameEnded &&
    !lootDelayPending.value &&
    Boolean(store.snapshot?.player?.is_alive) &&
    pendingLoot.value.length > 0,
)

const lootRotationMap = reactive<Record<string, number>>({})
const hoveredLootId = ref<string | null>(null)
const inspectedLootId = ref<string | null>(null)
const lootContextMenu = ref<{ itemId: string; x: number; y: number } | null>(null)
let suppressNextLootClick = false
let activeLootPointerCleanup: (() => void) | null = null

function getRotation(itemId: string): number {
  return (lootRotationMap[itemId] ?? 0) % 4
}

interface PackedLootItem {
  item: Item
  x: number
  y: number
  rotation: number
  cells: PolyominoCell[]
}

// 将待拾取战利品按真实异形轮廓自动紧凑排布到左侧 6×5 战利品大格子中
const packedLootLayout = computed(() => {
  const occupied = new Set<string>()
  const placed: PackedLootItem[] = []
  let rowsNeeded = LOOT_ROWS

  for (const item of pendingLoot.value) {
    const rot = getRotation(item.item_id)
    const mat = rotateShape(getNormalizedShape(item), rot)
    const h = mat.length
    const w = mat[0]?.length ?? 1
    const relCells = getShapeCells(item, rot)

    let foundX = 0
    let foundY = 0
    let ok = false

    for (let y = 0; y <= Math.max(rowsNeeded, y + h) && !ok; y += 1) {
      if (y > 20) break
      for (let x = 0; x <= LOOT_COLS - w; x += 1) {
        const fits = relCells.every(
          (c) =>
            x + c.dx >= 0 &&
            x + c.dx < LOOT_COLS &&
            !occupied.has(`${x + c.dx},${y + c.dy}`),
        )
        if (fits) {
          foundX = x
          foundY = y
          ok = true
          break
        }
      }
    }

    for (const c of relCells) {
      occupied.add(`${foundX + c.dx},${foundY + c.dy}`)
      rowsNeeded = Math.max(rowsNeeded, foundY + c.dy + 1)
    }

    const cells = buildPolyominoCells(mat, foundX, foundY)
    placed.push({ item, x: foundX, y: foundY, rotation: rot, cells })
  }

  return { rows: rowsNeeded, items: placed }
})

const inspectedLootItem = computed(
  () => pendingLoot.value.find((i) => i.item_id === inspectedLootId.value) ?? pendingLoot.value[0] ?? null,
)

const contextLootItem = computed(() =>
  lootContextMenu.value
    ? pendingLoot.value.find((i) => i.item_id === lootContextMenu.value?.itemId) ?? null
    : null,
)

function openLootContextMenu(e: MouseEvent, item: Item) {
  if (suppressNextLootClick && e.type === 'click') {
    suppressNextLootClick = false
    return
  }
  e.preventDefault()
  e.stopPropagation()
  inspectedLootId.value = item.item_id
  const menuW = 240
  const menuH = 240
  const x = Math.min(e.clientX + 6, Math.max(8, window.innerWidth - menuW - 8))
  const y = Math.min(e.clientY + 6, Math.max(8, window.innerHeight - menuH - 8))
  lootContextMenu.value = { itemId: item.item_id, x, y }
}

function closeLootContextMenu() {
  lootContextMenu.value = null
}

function toggleLootRotate(itemId: string) {
  lootRotationMap[itemId] = (getRotation(itemId) + 1) % 4
}

function cleanupLootPointerDrag() {
  if (activeLootPointerCleanup) {
    activeLootPointerCleanup()
    activeLootPointerCleanup = null
  }
}

function handleLootPointerDown(e: PointerEvent, item: Item) {
  if (e.button !== 0) return
  cleanupLootPointerDrag()

  const startX = e.clientX
  const startY = e.clientY
  const rot = getRotation(item.item_id)
  let started = false

  const onPointerMove = (moveEvt: PointerEvent) => {
    if (!started) {
      if (Math.hypot(moveEvt.clientX - startX, moveEvt.clientY - startY) < 4) return
      started = true
      if (document.activeElement instanceof HTMLElement) {
        document.activeElement.blur()
      }
      document.body.style.userSelect = 'none'
      closeLootContextMenu()
      inspectedLootId.value = item.item_id
      store.setDragging({
        source: 'loot',
        item,
        rotation: rot,
        rotated: rot % 2 === 1,
        pointerX: moveEvt.clientX,
        pointerY: moveEvt.clientY,
        cellSize: CELL_SIZE,
      })
      return
    }
    if (!store.draggingItem) {
      cleanupLootPointerDrag()
      return
    }
    store.updateDraggingPointer(moveEvt.clientX, moveEvt.clientY)
  }

  const finishDrag = (endEvt: PointerEvent, cancelled: boolean) => {
    cleanupLootPointerDrag()
    if (!started) return
    suppressNextLootClick = true
    window.setTimeout(() => {
      suppressNextLootClick = false
    }, 0)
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
  activeLootPointerCleanup = () => {
    document.body.style.userSelect = ''
    window.removeEventListener('pointermove', onPointerMove)
    window.removeEventListener('pointerup', onPointerUp)
    window.removeEventListener('pointercancel', onPointerCancel)
  }
}

function handleGlobalClick() {
  if (lootContextMenu.value) closeLootContextMenu()
}

function handleGlobalKeyDown(e: KeyboardEvent) {
  if (e.key === 'Escape' && lootContextMenu.value) {
    closeLootContextMenu()
    return
  }
  if (isOpen.value && !store.draggingItem && !e.repeat && isRotateKeyEvent(e)) {
    const targetId = hoveredLootId.value ?? lootContextMenu.value?.itemId ?? null
    if (!targetId) return
    e.preventDefault()
    toggleLootRotate(targetId)
  }
}

onMounted(() => {
  window.addEventListener('click', handleGlobalClick)
  window.addEventListener('keydown', handleGlobalKeyDown)
})

onUnmounted(() => {
  cleanupLootPointerDrag()
  window.removeEventListener('click', handleGlobalClick)
  window.removeEventListener('keydown', handleGlobalKeyDown)
  if (lootDelayTimer !== null) {
    window.clearTimeout(lootDelayTimer)
    lootDelayTimer = null
  }
})

interface AttrComparison {
  label: string
  cur: number
  next: number
  delta: number
}

function comparisonFor(item: Item | null): AttrComparison[] {
  const player = store.snapshot?.player
  if (!item || !player) return []
  return Object.entries(item.modifiers)
    .filter(([k]) => k in player.effective_attributes)
    .map(([attr, mod]) => {
      const cur = player.effective_attributes[attr as AttrKey]
      const next = Math.max(0, Math.min(100, cur + mod))
      return { label: ATTR_LABELS[attr] ?? attr, cur, next, delta: next - cur }
    })
}

const inspectedComparison = computed(() => comparisonFor(inspectedLootItem.value))

function lootIconBox(packed: PackedLootItem) {
  const xs = packed.cells.map((c) => c.gx)
  const ys = packed.cells.map((c) => c.gy)
  const minX = Math.min(...xs)
  const minY = Math.min(...ys)
  return computeIconBox(
    minX,
    minY,
    Math.max(...xs) - minX + 1,
    Math.max(...ys) - minY + 1,
    CELL_SIZE,
  )
}
</script>

<template>
  <Teleport to="body">
    <div
      v-if="isOpen"
      class="fixed inset-0 z-50 flex items-center justify-center bg-[#1a1c2c]/80 p-4"
      @click="closeLootContextMenu"
    >
      <div
        class="max-h-[92vh] w-full max-w-4xl overflow-y-auto border-4 border-[#1a1c2c] bg-white p-5 shadow-[8px_8px_0_#1a1c2c] md:p-6"
        @click.stop="closeLootContextMenu"
      >
        <!-- 弹窗抬头 -->
        <div class="flex items-center justify-between border-b-2 border-[#1a1c2c] pb-3.5">
          <div class="flex items-center gap-3">
            <div
              class="flex h-10 w-10 items-center justify-center border-2 border-[#1a1c2c] bg-[#ffec27] text-[#1a1c2c]"
            >
              <PackageOpen class="h-5 w-5" />
            </div>
            <div>
              <h2 class="font-serif-rpg text-lg font-bold text-[#1a1c2c]">
                战利品搜刮（剩余 {{ pendingLoot.length }} 件）
              </h2>
              <p class="mt-0.5 text-[11px] text-[#1a1c2c]/60">
                直接将左侧异形物品拖入右侧行囊；左右两边均可点击或右键物品弹出菜单（旋转 / 使用 / 丢弃），拖拽时按
                <kbd class="font-mono-rpg border-2 border-[#1a1c2c] bg-[#f4f4f4] px-1 py-0.5 text-[10px] font-bold text-[#1a1c2c]">R</kbd>
                旋转。
              </p>
            </div>
          </div>

          <button
            type="button"
            title="放弃剩余战利品并关闭"
            class="crpg-btn-ghost p-1.5"
            @click="store.clearLoot()"
          >
            <X class="h-5 w-5" />
          </button>
        </div>

        <!-- 双大格子并排 -->
        <div class="mt-4 grid gap-5 lg:grid-cols-2 lg:divide-x-2 lg:divide-[#1a1c2c]/20">
          <!-- 左栏：战利品大格子 -->
          <div class="flex flex-col items-center space-y-2.5 pt-1">
            <div class="flex w-full items-center justify-between">
              <span class="flex items-center gap-1.5 text-xs font-bold text-[#1a1c2c]">
                <PackageOpen class="h-3.5 w-3.5 text-[#ff004d]" />
                待拾取战利品 ({{ LOOT_COLS }}×{{ packedLootLayout.rows }})
              </span>
              <span class="text-[10.5px] text-[#1a1c2c]/60">拖入右侧拾取</span>
            </div>

            <div
              class="relative shrink-0 select-none overflow-hidden border-2 border-[#1a1c2c] bg-[#f4f4f4]"
              :style="{
                width: `${LOOT_COLS * CELL_SIZE}px`,
                height: `${packedLootLayout.rows * CELL_SIZE}px`,
              }"
            >
              <!-- 底层格子线 -->
              <div
                class="grid"
                :style="{
                  gridTemplateColumns: `repeat(${LOOT_COLS}, ${CELL_SIZE}px)`,
                  gridTemplateRows: `repeat(${packedLootLayout.rows}, ${CELL_SIZE}px)`,
                }"
              >
                <template v-for="y in packedLootLayout.rows" :key="y">
                  <div
                    v-for="x in LOOT_COLS"
                    :key="`l-${x}-${y}`"
                    class="border border-[#1a1c2c]/10"
                  />
                </template>
              </div>

              <!-- 战利品真实异形渲染层 -->
              <template v-for="packed in packedLootLayout.items" :key="packed.item.item_id">
                <div
                  v-for="cell in packed.cells"
                  :key="`${packed.item.item_id}-${cell.dx}-${cell.dy}`"
                  class="touch-none absolute z-10 cursor-grab active:cursor-grabbing"
                  :class="[
                    store.draggingItem?.item.item_id === packed.item.item_id
                      ? 'opacity-30 pointer-events-none'
                      : '',
                    hoveredLootId === packed.item.item_id || inspectedLootId === packed.item.item_id
                      ? 'z-20 outline-2 -outline-offset-2 outline-[#ff004d]'
                      : '',
                  ]"
                  :style="{
                    left: `${cell.gx * CELL_SIZE}px`,
                    top: `${cell.gy * CELL_SIZE}px`,
                    width: `${CELL_SIZE}px`,
                    height: `${CELL_SIZE}px`,
                    backgroundColor: RARITY_CELL_STYLES[packed.item.rarity].fill,
                    color: RARITY_CELL_STYLES[packed.item.rarity].text,
                    borderTop: cell.hasTop
                      ? '1px solid rgba(26,28,44,0.25)'
                      : `2px solid ${RARITY_CELL_STYLES[packed.item.rarity].border}`,
                    borderRight: cell.hasRight
                      ? '1px solid rgba(26,28,44,0.25)'
                      : `2px solid ${RARITY_CELL_STYLES[packed.item.rarity].border}`,
                    borderBottom: cell.hasBottom
                      ? '1px solid rgba(26,28,44,0.25)'
                      : `2px solid ${RARITY_CELL_STYLES[packed.item.rarity].border}`,
                    borderLeft: cell.hasLeft
                      ? '1px solid rgba(26,28,44,0.25)'
                      : `2px solid ${RARITY_CELL_STYLES[packed.item.rarity].border}`,
                  }"
                  @mouseenter="
                    () => {
                      hoveredLootId = packed.item.item_id
                      inspectedLootId = packed.item.item_id
                    }
                  "
                  @mouseleave="hoveredLootId = hoveredLootId === packed.item.item_id ? null : hoveredLootId"
                  @click="openLootContextMenu($event, packed.item)"
                  @contextmenu="openLootContextMenu($event, packed.item)"
                  @pointerdown="handleLootPointerDown($event, packed.item)"
                >
                  <span
                    v-if="cell.isLabelCell"
                    class="font-serif-rpg pointer-events-none absolute inset-x-0.5 top-0.5 truncate text-[10.5px] font-bold leading-tight"
                  >
                    {{ packed.item.name }}
                  </span>
                </div>
              </template>

              <!-- 8-bit 像素图标层：居中覆盖物品外接框，不拦截拖拽 -->
              <div
                v-for="packed in packedLootLayout.items"
                :key="`icon-${packed.item.item_id}`"
                class="pointer-events-none absolute z-30 flex items-center justify-center pt-2.5"
                :class="
                  store.draggingItem?.item.item_id === packed.item.item_id ? 'opacity-30' : ''
                "
                :style="{
                  left: `${lootIconBox(packed).left}px`,
                  top: `${lootIconBox(packed).top}px`,
                  width: `${lootIconBox(packed).width}px`,
                  height: `${lootIconBox(packed).height}px`,
                }"
              >
                <PixelIcon :icon="packed.item.icon" :size="lootIconBox(packed).size" />
              </div>
            </div>

            <!-- 战利品悬停详情条 -->
            <div
              v-if="inspectedLootItem"
              class="crpg-inset w-full px-3 py-2 text-xs"
            >
              <div class="flex flex-wrap items-center justify-between gap-2">
                <div class="flex items-center gap-2">
                  <PixelIcon :icon="inspectedLootItem.icon" :size="24" class="shrink-0" />
                  <span class="font-serif-rpg font-bold text-[#1a1c2c]">
                    {{ inspectedLootItem.name }}
                  </span>
                  <span
                    class="px-1.5 py-0.5 text-[10px]"
                    :class="RARITY_META[inspectedLootItem.rarity].badgeClass"
                  >
                    {{ RARITY_META[inspectedLootItem.rarity].label }}
                  </span>
                </div>
                <span class="font-mono-rpg text-[10.5px] font-bold text-[#1a1c2c]">
                  {{
                    Object.keys(inspectedLootItem.modifiers).length > 0
                      ? formatMods(inspectedLootItem.modifiers)
                      : `占 ${getShapeCells(inspectedLootItem, getRotation(inspectedLootItem.item_id)).length} 格`
                  }}
                </span>
              </div>
              <p class="mt-1 text-[11px] leading-relaxed text-[#1a1c2c]/60">
                {{ inspectedLootItem.description }}
              </p>
              <div
                v-if="inspectedComparison.length > 0"
                class="mt-1.5 flex flex-wrap items-center gap-1.5 border-t-2 border-[#1a1c2c]/20 pt-1.5"
              >
                <span class="text-[10px] font-bold text-[#1a1c2c]/60">拾取后：</span>
                <span
                  v-for="c in inspectedComparison"
                  :key="c.label"
                  class="font-mono-rpg border-2 border-[#1a1c2c] bg-white px-1.5 py-0.5 text-[10.5px] font-bold text-[#1a1c2c]"
                >
                  {{ c.label }} {{ c.cur }}→{{ c.next }}
                  <span
                    :class="c.delta > 0 ? 'bg-[#00e436] px-0.5 text-[#1a1c2c]' : 'text-[#1a1c2c]/45'"
                  >
                    {{ c.delta > 0 ? `+${c.delta}` : '上限' }}
                  </span>
                </span>
              </div>
            </div>
          </div>

          <!-- 右栏：物品栏 -->
          <div class="flex flex-col items-center pt-1 lg:pl-5">
            <TarkovInventory :cell-size="CELL_SIZE" :show-inspector="false" />
          </div>
        </div>

        <!-- 底部收尾栏 -->
        <div class="mt-5 flex flex-wrap items-center justify-between gap-3 border-t-2 border-[#1a1c2c] pt-3.5">
          <span class="text-xs text-[#1a1c2c]/60">
            放入右侧行囊后即时生效；左右格子内的物品均可点击或右键进行旋转、使用或丢弃。
          </span>
          <button
            type="button"
            class="border-4 border-[#1a1c2c] bg-white px-4 py-2 text-xs font-bold uppercase tracking-wider text-[#ff004d] shadow-[4px_4px_0_#1a1c2c] hover:bg-[#ff004d] hover:text-white active:translate-x-[4px] active:translate-y-[4px] active:shadow-none"
            @click="store.clearLoot()"
          >
            放弃剩余并关闭
          </button>
        </div>
      </div>

      <!-- 战利品格子 Windows 右键风格菜单（含物品详细信息） -->
      <div
        v-if="lootContextMenu && contextLootItem"
        class="fixed z-[80] w-[236px] border-4 border-[#1a1c2c] bg-white py-1 shadow-[4px_4px_0_#1a1c2c]"
        :style="{ left: `${lootContextMenu.x}px`, top: `${lootContextMenu.y}px` }"
        @click.stop
        @contextmenu.prevent
      >
        <div class="space-y-1.5 border-b-2 border-[#1a1c2c]/20 px-3 py-2">
          <div class="flex items-center justify-between gap-2">
            <span class="flex min-w-0 items-center gap-1.5">
              <PixelIcon :icon="contextLootItem.icon" :size="20" class="shrink-0" />
              <span class="font-serif-rpg truncate text-xs font-bold text-[#1a1c2c]">
                {{ contextLootItem.name }}
              </span>
            </span>
            <span
              class="shrink-0 px-1.5 py-0.5 text-[9.5px]"
              :class="RARITY_META[contextLootItem.rarity].badgeClass"
            >
              {{ RARITY_META[contextLootItem.rarity].label }}
            </span>
          </div>
          <p class="text-[11px] leading-relaxed text-[#1a1c2c]/60">
            {{ contextLootItem.description || '暂无描述。' }}
          </p>
          <div
            v-if="Object.keys(contextLootItem.modifiers).length > 0"
            class="font-mono-rpg text-[10.5px] font-bold text-[#1a1c2c]"
          >
            加成：{{ formatMods(contextLootItem.modifiers) }}
          </div>
          <div
            v-if="comparisonFor(contextLootItem).length > 0"
            class="flex flex-wrap gap-1"
          >
            <span
              v-for="c in comparisonFor(contextLootItem)"
              :key="c.label"
              class="font-mono-rpg border-2 border-[#1a1c2c] bg-white px-1 py-0.5 text-[10px] font-bold text-[#1a1c2c]"
            >
              {{ c.label }} {{ c.cur }}→{{ c.next }}
              <span :class="c.delta > 0 ? 'bg-[#00e436] px-0.5' : 'text-[#1a1c2c]/45'">
                {{ c.delta > 0 ? `+${c.delta}` : '上限' }}
              </span>
            </span>
          </div>
          <div
            v-if="(contextLootItem.heal_hp ?? 0) > 0 || (contextLootItem.heal_mp ?? 0) > 0"
            class="font-mono-rpg text-[10.5px] font-bold text-[#1a1c2c]"
          >
            恢复：
            <span v-if="(contextLootItem.heal_hp ?? 0) > 0">HP +{{ contextLootItem.heal_hp }} </span>
            <span v-if="(contextLootItem.heal_mp ?? 0) > 0">MP +{{ contextLootItem.heal_mp }}</span>
          </div>
          <div class="font-mono-rpg text-[10px] text-[#1a1c2c]/45">
            占 {{ getShapeCells(contextLootItem, getRotation(contextLootItem.item_id)).length }} 格 · 拖入右侧行囊拾取
          </div>
        </div>

        <button
          type="button"
          class="flex w-full items-center gap-2 px-3 py-1.5 text-left text-xs font-bold text-[#1a1c2c] hover:bg-[#29adff] hover:text-white"
          @click="
            () => {
              const id = contextLootItem!.item_id
              closeLootContextMenu()
              toggleLootRotate(id)
            }
          "
        >
          <RotateCw class="h-3.5 w-3.5" />
          顺时针旋转 90°
        </button>

        <div class="my-1 border-t-2 border-[#1a1c2c]/20" />

        <button
          type="button"
          class="flex w-full items-center gap-2 px-3 py-1.5 text-left text-xs font-bold text-[#ff004d] hover:bg-[#ff004d] hover:text-white"
          @click="
            () => {
              const id = contextLootItem!.item_id
              closeLootContextMenu()
              store.discardLoot(id)
            }
          "
        >
          <Trash2 class="h-3.5 w-3.5" />
          放弃该战利品
        </button>
      </div>
    </div>
  </Teleport>
</template>