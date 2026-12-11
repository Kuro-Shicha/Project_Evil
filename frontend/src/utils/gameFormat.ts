import {
  ATTR_LABELS,
  type Attributes,
  type Entity,
  type MapGenConfig,
} from '../types/game'

export function createDefaultMapConfig(cfg?: Partial<MapGenConfig>): MapGenConfig {
  return {
    num_layers: cfg?.num_layers ?? 9,
    min_nodes_per_layer: cfg?.min_nodes_per_layer ?? 2,
    max_nodes_per_layer: cfg?.max_nodes_per_layer ?? 4,
    enemy_strength: cfg?.enemy_strength ?? 1.0,
    node_weights: {
      town: cfg?.node_weights?.town ?? 0.15,
      event: cfg?.node_weights?.event ?? 0.42,
      combat: cfg?.node_weights?.combat ?? 0.43,
    },
  }
}

export const ATTR_KEYS: Array<keyof Attributes> = [
  'strength',
  'dexterity',
  'intelligence',
  'fortune',
  'will',
  'tolerance',
]

export function barPercent(current: number, max: number): number {
  if (!max || max <= 0) return 0
  return Math.max(0, Math.min(100, (current / max) * 100))
}

export function attrDelta(entity: Entity, key: keyof Attributes): number {
  return entity.effective_attributes[key] - entity.attributes[key]
}

export function isBuffEffect(modifier: Record<string, number>): boolean {
  const vals = Object.values(modifier || {})
  return vals.length > 0 && vals.every((v) => v >= 0) && vals.some((v) => v > 0)
}

export function formatMods(mods: Record<string, number>): string {
  return Object.entries(mods)
    .map(([k, v]) => `${ATTR_LABELS[k] ?? k}${v > 0 ? `+${v}` : v}`)
    .join(' · ')
}

export function formatEffectModifiers(mods: Record<string, number>): string {
  return Object.entries(mods)
    .map(([k, v]) => `${ATTR_LABELS[k] || k}${v > 0 ? `+${v}` : v}`)
    .join(' ')
}

export function formatStateFieldLabel(field: string, moveLabel = '位置'): string {
  if (field === 'hp') return 'HP'
  if (field === 'mp') return 'MP'
  if (field === 'gold') return '金币'
  if (field === 'supplies') return '补给'
  if (field === 'stress') return '压力'
  if (field === 'is_alive') return '状态'
  if (field === 'extra_dice') return '额外骰'
  if (field === 'status_effects') return '效果'
  if (field === 'current_node') return moveLabel
  return ATTR_LABELS[field] ?? field
}

export function formatStateValue(val: unknown): string {
  if (typeof val === 'boolean') return val ? '存活' : '阵亡'
  if (Array.isArray(val)) return val.length ? val.join(', ') : '无'
  return String(val ?? '-')
}
