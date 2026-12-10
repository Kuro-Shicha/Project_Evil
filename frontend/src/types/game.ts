export type NodeType = 'town' | 'event' | 'combat'

export type CheckOutcome =
  | 'critical_success'
  | 'success'
  | 'hard_success'
  | 'failure'
  | 'critical_failure'

export type AttrKey =
  | 'strength'
  | 'dexterity'
  | 'intelligence'
  | 'fortune'
  | 'will'
  | 'tolerance'

export interface Attributes {
  strength: number
  dexterity: number
  intelligence: number
  fortune: number
  will: number
  tolerance: number
}

export interface StatusEffect {
  name: string
  modifier: Record<string, number>
  duration: number
}

export type ItemRarity = 'common' | 'rare' | 'epic'

export interface Item {
  item_id: string
  name: string
  description: string
  rarity: ItemRarity
  width: number
  height: number
  modifiers: Record<string, number>
}

export interface PlacedItem {
  item: Item
  x: number
  y: number
  rotated: boolean
}

export interface InventoryGrid {
  cols: number
  rows: number
  items: PlacedItem[]
  pending_loot: Item[]
}

export interface Entity {
  entity_id: string
  name: string
  is_player: boolean
  attributes: Attributes
  effective_attributes: Attributes
  hp: number
  max_hp: number
  mp: number
  max_mp: number
  is_alive: boolean
  extra_dice: number[]
  status_effects: StatusEffect[]
  inventory?: InventoryGrid
}

export interface MapNode {
  node_id: string
  node_name: string
  node_type: NodeType
  description: string
  difficulty: number
  neighbor_nodes: string[]
  enemy_ids: string[]
  visited: boolean
}

export interface NeighborInfo {
  node_id: string
  node_name: string
  node_type: NodeType
}

export interface WorldState {
  version: number
  action_count: number
  current_node_id: string
}

export interface WorldMeta {
  world_id?: string
  title?: string
  genre?: string
  background_prompt?: string
  goal?: string
}

export interface WorldTemplateSummary {
  world_id: string
  title: string
  genre: string
  goal: string
  node_count: number
  enemy_count: number
}

export interface WorldTemplateDetail {
  world_id: string
  title: string
  genre: string
  background_prompt: string
  goal: string
  start_node_id: string
  nodes: MapNode[]
  enemies: Entity[]
}

export interface CharacterProfile {
  profile_id: string
  name: string
  bio: string
  allocation: Attributes
  attributes: Attributes
  max_hp: number
  max_mp: number
}

export interface LLMConfigItem {
  config_id: string
  name: string
  base_url: string
  model: string
  api_key_masked: string
  has_api_key: boolean
  temperature: number
  is_active: boolean
}

export interface NodeSummary {
  node_id: string
  node_name: string
  node_type: NodeType
  difficulty: number
  neighbor_nodes: string[]
  visited: boolean
  event_resolved?: boolean
}

export interface GameSnapshot {
  world: WorldState
  world_meta?: WorldMeta
  current_node: MapNode | null
  can_move?: boolean
  move_lock_reason?: string | null
  neighbors: NeighborInfo[]
  all_nodes?: NodeSummary[]
  node_enemies: Entity[]
  player: Entity | null
}

export interface ComboItem {
  name: string
  bonus: number
}

export interface RollDetail {
  attr_name: AttrKey | string
  attr_value: number
  difficulty: number
  base_roll: number
  extra_dice: number[]
  extra_rolls: number[]
  combos: ComboItem[]
  combo_bonus: number
  final_value: number
  outcome: CheckOutcome
}

export interface StateChange {
  scope: 'world' | 'entity' | 'attribute'
  entity_id?: string
  entity_name?: string
  field: string
  before: unknown
  after: unknown
  delta?: number
}

export interface TurnResultPayload {
  action: Record<string, unknown>
  rolls: RollDetail[]
  state_changes: StateChange[]
  result: Record<string, unknown> | null
}

export interface FeedItem {
  id: string
  role: 'player' | 'dm' | 'system'
  text: string
  rolls?: RollDetail[]
  stateChanges?: StateChange[]
  ruleError?: string
  streaming?: boolean
  timestamp: string
}

export const ATTR_LABELS: Record<string, string> = {
  strength: '力量',
  dexterity: '敏捷',
  intelligence: '智力',
  fortune: '运气',
  will: '意志',
  tolerance: '耐受',
}

export const NODE_TYPE_META: Record<
  NodeType,
  { label: string; color: string; badgeClass: string }
> = {
  town: {
    label: '城镇',
    color: '#34d399',
    badgeClass: 'bg-emerald-500/15 text-emerald-300 border-emerald-500/40',
  },
  event: {
    label: '事件',
    color: '#fbbf24',
    badgeClass: 'bg-amber-500/15 text-amber-300 border-amber-500/40',
  },
  combat: {
    label: '战斗',
    color: '#f87171',
    badgeClass: 'bg-rose-500/15 text-rose-300 border-rose-500/40',
  },
}

export const OUTCOME_META: Record<
  CheckOutcome,
  { label: string; badgeClass: string; glowClass: string }
> = {
  critical_success: {
    label: '大成功',
    badgeClass: 'bg-amber-400/20 text-amber-200 border-amber-400/60',
    glowClass: 'border-amber-400/50 shadow-[0_0_24px_-6px_rgba(251,191,36,0.45)]',
  },
  success: {
    label: '成功',
    badgeClass: 'bg-emerald-500/20 text-emerald-200 border-emerald-400/50',
    glowClass: 'border-emerald-500/40',
  },
  hard_success: {
    label: '艰难成功',
    badgeClass: 'bg-sky-500/20 text-sky-200 border-sky-400/50',
    glowClass: 'border-sky-500/40',
  },
  failure: {
    label: '失败',
    badgeClass: 'bg-stone-700/60 text-stone-300 border-stone-500/50',
    glowClass: 'border-stone-600/50',
  },
  critical_failure: {
    label: '大失败',
    badgeClass: 'bg-rose-600/25 text-rose-200 border-rose-500/60',
    glowClass: 'border-rose-500/60 shadow-[0_0_24px_-6px_rgba(244,63,94,0.5)]',
  },
}

export const COMBO_LABELS: Record<string, string> = {
  all_same: '全同点（豹子）',
  sequence: '三连顺子',
}

export const RARITY_META: Record<
  ItemRarity,
  { label: string; cardClass: string; badgeClass: string }
> = {
  common: {
    label: '普通',
    cardClass: 'border-stone-500/70 bg-stone-800/90 text-stone-100',
    badgeClass: 'bg-stone-700/80 text-stone-300',
  },
  rare: {
    label: '稀有',
    cardClass: 'border-sky-400/70 bg-sky-950/85 text-sky-100',
    badgeClass: 'bg-sky-500/25 text-sky-200',
  },
  epic: {
    label: '史诗',
    cardClass: 'border-amber-400/80 bg-amber-950/85 text-amber-100',
    badgeClass: 'bg-amber-500/25 text-amber-200',
  },
}
