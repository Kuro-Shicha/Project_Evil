import type { Item, ItemRarity, PlacedItem } from '../types/game'

export interface PolyominoCell {
  dx: number
  dy: number
  gx: number
  gy: number
  hasTop: boolean
  hasRight: boolean
  hasBottom: boolean
  hasLeft: boolean
  isLabelCell: boolean
}

export interface IconBox {
  left: number
  top: number
  width: number
  height: number
  size: number
}

export const RARITY_CELL_STYLES: Record<
  ItemRarity,
  { fill: string; border: string; text: string }
> = {
  common: {
    fill: '#f4f4f4',
    border: '#1a1c2c',
    text: '#1a1c2c',
  },
  rare: {
    fill: '#29adff',
    border: '#1a1c2c',
    text: '#1a1c2c',
  },
  epic: {
    fill: '#ffec27',
    border: '#1a1c2c',
    text: '#1a1c2c',
  },
}

export const RARITY_PIXEL_BADGE: Record<ItemRarity, string> = {
  common: 'border-2 border-[#1a1c2c]/40 bg-[#f4f4f4] text-[#1a1c2c]',
  rare: 'bg-[#29adff] text-[#1a1c2c]',
  epic: 'bg-[#ffec27] text-[#1a1c2c]',
}

export function getNormalizedShape(item: Item): number[][] {
  if (Array.isArray(item.shape) && item.shape.length > 0 && Array.isArray(item.shape[0])) {
    return item.shape.map((row) => row.map((v) => (v ? 1 : 0)))
  }
  const h = Math.max(1, item.height || 1)
  const w = Math.max(1, item.width || 1)
  return Array.from({ length: h }, () => Array.from({ length: w }, () => 1))
}

export function rotateShape(shape: number[][], rotation = 0): number[][] {
  let mat = shape.map((r) => [...r])
  const steps = ((rotation % 4) + 4) % 4
  for (let s = 0; s < steps; s += 1) {
    if (mat.length === 0 || mat[0].length === 0) break
    const rows = mat.length
    const cols = mat[0].length
    const next: number[][] = []
    for (let c = 0; c < cols; c += 1) {
      const row: number[] = []
      for (let r = rows - 1; r >= 0; r -= 1) {
        row.push(mat[r][c])
      }
      next.push(row)
    }
    mat = next
  }
  return mat
}

export function getItemRotation(placed: PlacedItem): number {
  if (typeof placed.rotation === 'number') return ((placed.rotation % 4) + 4) % 4
  return placed.rotated ? 1 : 0
}

export function getShapeCells(item: Item, rotation = 0): Array<{ dx: number; dy: number }> {
  const mat = rotateShape(getNormalizedShape(item), rotation)
  const cells: Array<{ dx: number; dy: number }> = []
  for (let r = 0; r < mat.length; r += 1) {
    for (let c = 0; c < mat[r].length; c += 1) {
      if (mat[r][c]) cells.push({ dx: c, dy: r })
    }
  }
  return cells
}

/** 根据 0/1 矩阵构建每个实心格的四邻边连通信息、绝对坐标与标签锚点 */
export function buildPolyominoCells(mat: number[][], offsetX = 0, offsetY = 0): PolyominoCell[] {
  const h = mat.length
  const w = mat[0]?.length ?? 0
  let bestRow = 0
  let bestCount = -1
  for (let r = 0; r < h; r += 1) {
    const cnt = mat[r].reduce((a, b) => a + b, 0)
    if (cnt > bestCount) {
      bestCount = cnt
      bestRow = r
    }
  }
  const labelCol = mat[bestRow]?.findIndex((v) => v === 1) ?? 0

  const cells: PolyominoCell[] = []
  for (let r = 0; r < h; r += 1) {
    for (let c = 0; c < w; c += 1) {
      if (!mat[r][c]) continue
      cells.push({
        dx: c,
        dy: r,
        gx: offsetX + c,
        gy: offsetY + r,
        hasTop: r > 0 && Boolean(mat[r - 1][c]),
        hasRight: c + 1 < w && Boolean(mat[r][c + 1]),
        hasBottom: r + 1 < h && Boolean(mat[r + 1][c]),
        hasLeft: c > 0 && Boolean(mat[r][c - 1]),
        isLabelCell: r === bestRow && c === labelCol,
      })
    }
  }
  return cells
}

/** 计算多联骨牌外接框内居中像素图标的定位与尺寸 */
export function computeIconBox(
  originX: number,
  originY: number,
  cols: number,
  rows: number,
  cellSize: number,
): IconBox {
  const w = Math.max(1, cols)
  const h = Math.max(1, rows)
  return {
    left: originX * cellSize,
    top: originY * cellSize,
    width: w * cellSize,
    height: h * cellSize,
    size: Math.max(16, Math.min(w, h) * cellSize - 14),
  }
}

/** 判断事件目标是否处于文本输入控件内，避免拦截正常打字 */
export function isEditableEventTarget(target: EventTarget | null): boolean {
  if (!(target instanceof HTMLElement)) return false
  const tag = target.tagName
  return (
    tag === 'INPUT' ||
    tag === 'TEXTAREA' ||
    tag === 'SELECT' ||
    target.isContentEditable
  )
}

/** 判断是否按下了用于旋转物品的 R 键（兼容大小写与中文输入法下的物理键位） */
export function isRotateKeyEvent(e: KeyboardEvent): boolean {
  if (e.ctrlKey || e.metaKey || e.altKey) return false
  if (isEditableEventTarget(e.target)) return false
  return e.key === 'r' || e.key === 'R' || e.code === 'KeyR'
}

export type GridDropResolver = (clientX: number, clientY: number) => { x: number; y: number } | null

const gridDropResolvers = new Set<GridDropResolver>()

export function registerInventoryGridResolver(resolver: GridDropResolver): () => void {
  gridDropResolvers.add(resolver)
  return () => {
    gridDropResolvers.delete(resolver)
  }
}

export function resolveInventoryDropCell(
  clientX: number,
  clientY: number,
): { x: number; y: number } | null {
  for (const resolver of gridDropResolvers) {
    const hit = resolver(clientX, clientY)
    if (hit) return hit
  }
  return null
}
