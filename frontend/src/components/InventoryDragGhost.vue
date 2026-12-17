<script setup lang="ts">
import { computed } from 'vue'
import PixelIcon from './PixelIcon.vue'
import { useGameStore } from '../stores/gameStore'
import {
  RARITY_CELL_STYLES,
  buildPolyominoCells,
  computeIconBox,
  getNormalizedShape,
  rotateShape,
} from '../utils/inventoryGrid'

const store = useGameStore()

const drag = computed(() => store.draggingItem)

const ghostData = computed(() => {
  const cur = drag.value
  if (!cur) return null
  const mat = rotateShape(getNormalizedShape(cur.item), cur.rotation)
  const cells = buildPolyominoCells(mat, 0, 0)
  const cols = mat[0]?.length ?? 1
  const rows = mat.length || 1
  const cellSize = cur.cellSize
  const iconBox = computeIconBox(0, 0, cols, rows, cellSize)
  return {
    item: cur.item,
    cells,
    cols,
    rows,
    cellSize,
    iconBox,
    left: cur.pointerX - cellSize / 2,
    top: cur.pointerY - cellSize / 2,
  }
})
</script>

<template>
  <Teleport to="body">
    <div
      v-if="ghostData"
      class="pointer-events-none fixed z-[100] select-none"
      :style="{
        left: `${ghostData.left}px`,
        top: `${ghostData.top}px`,
        width: `${ghostData.cols * ghostData.cellSize}px`,
        height: `${ghostData.rows * ghostData.cellSize}px`,
      }"
    >
      <div
        v-for="cell in ghostData.cells"
        :key="`ghost-${cell.dx}-${cell.dy}`"
        class="absolute opacity-90 shadow-[3px_3px_0_rgba(26,28,44,0.45)]"
        :style="{
          left: `${cell.dx * ghostData.cellSize}px`,
          top: `${cell.dy * ghostData.cellSize}px`,
          width: `${ghostData.cellSize}px`,
          height: `${ghostData.cellSize}px`,
          backgroundColor: RARITY_CELL_STYLES[ghostData.item.rarity].fill,
          color: RARITY_CELL_STYLES[ghostData.item.rarity].text,
          borderTop: cell.hasTop
            ? '1px solid rgba(26,28,44,0.18)'
            : `2px solid ${RARITY_CELL_STYLES[ghostData.item.rarity].border}`,
          borderRight: cell.hasRight
            ? '1px solid rgba(26,28,44,0.18)'
            : `2px solid ${RARITY_CELL_STYLES[ghostData.item.rarity].border}`,
          borderBottom: cell.hasBottom
            ? '1px solid rgba(26,28,44,0.18)'
            : `2px solid ${RARITY_CELL_STYLES[ghostData.item.rarity].border}`,
          borderLeft: cell.hasLeft
            ? '1px solid rgba(26,28,44,0.18)'
            : `2px solid ${RARITY_CELL_STYLES[ghostData.item.rarity].border}`,
        }"
      >
        <span
          v-if="cell.isLabelCell"
          class="font-serif-rpg pointer-events-none absolute inset-x-0.5 top-0.5 truncate text-[10px] font-bold leading-tight"
        >
          {{ ghostData.item.name }}
        </span>
      </div>

      <div
        class="pointer-events-none absolute z-20 flex items-center justify-center pt-2.5"
        :style="{
          left: `${ghostData.iconBox.left}px`,
          top: `${ghostData.iconBox.top}px`,
          width: `${ghostData.iconBox.width}px`,
          height: `${ghostData.iconBox.height}px`,
        }"
      >
        <PixelIcon :icon="ghostData.item.icon" :size="ghostData.iconBox.size" />
      </div>

      <div
        class="font-mono-rpg pointer-events-none absolute -bottom-6 left-0 whitespace-nowrap border-2 border-[#1a1c2c] bg-[#1a1c2c] px-1.5 py-0.5 text-[10px] font-bold text-[#ffec27]"
      >
        按 R 旋转 · Esc 取消
      </div>
    </div>
  </Teleport>
</template>
