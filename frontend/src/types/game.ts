export type NodeType = 'town' | 'event' | 'combat'

export type EventType = 'combat' | 'encounter' | 'rest'

export interface NodeEvent {
  event_id: string
  event_type: EventType
  title: string
  description: string
  resolved: boolean
}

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
  item_type?: 'gear' | 'consumable' | 'key'
  heal_hp?: number
  heal_mp?: number
  key_tag?: string | null
}

export interface Skill {
  skill_id: string
  name: string
  description: string
  attr_name: AttrKey
  mp_cost: number
  target_type: 'enemy' | 'self'
  effect_type: 'damage' | 'debuff_attack' | 'heal' | 'buff'
  damage_bonus: number
  heal_amount: number
  pierce_tolerance: boolean
  status_name?: string | null
  status_modifier: Record<string, number>
  status_duration: number
}

export interface NpcInfo {
  npc_id: string
  name: string
  role: string
  description: string
  dialogue_hint?: string
  is_alive: boolean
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
  skills?: Skill[]
  pending_skills?: Skill[]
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
  event_resolved?: boolean
  active_event?: NodeEvent | null
  layer?: number
  is_boss_node?: boolean
  content_generated?: boolean
}

export interface NeighborInfo {
  node_id: string
  node_name: string
  node_type: NodeType
  visited?: boolean
  is_boss_node?: boolean
}

export interface WorldState {
  version: number
  action_count: number
  current_node_id: string
}

export interface NodeWeightConfig {
  town: number
  event: number
  combat: number
}

export interface MapGenConfig {
  num_layers: number
  min_nodes_per_layer: number
  max_nodes_per_layer: number
  node_weights: NodeWeightConfig
  enemy_strength: number
}

export interface WorldMeta {
  world_id?: string
  title?: string
  genre?: string
  background_prompt?: string
  goal?: string
  map_config?: MapGenConfig
}

export interface WorldTemplateSummary {
  world_id: string
  title: string
  genre: string
  goal: string
  node_count: number
  enemy_count: number
  map_config?: MapGenConfig
}

export interface WorldTemplateDetail {
  world_id: string
  title: string
  genre: string
  background_prompt: string
  goal: string
  map_config?: MapGenConfig
  start_node_id?: string | null
  nodes?: MapNode[]
  enemies?: Entity[]
}

export interface CharacterProfile {
  profile_id: string
  name: string
  bio: string
  allocation: Attributes
  attributes: Attributes
  max_hp: number
  max_mp: number
  starter_skill?: Skill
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
  active_event_type?: EventType | null
  layer?: number
  is_boss_node?: boolean
  content_generated?: boolean
}

export interface GameSnapshot {
  world: WorldState
  world_meta?: WorldMeta
  game_status?: 'playing' | 'victory' | 'defeat'
  current_node: MapNode | null
  can_move?: boolean
  move_lock_reason?: string | null
  neighbors: NeighborInfo[]
  all_nodes?: NodeSummary[]
  node_enemies: Entity[]
  node_npcs?: NpcInfo[]
  player: Entity | null
}

export interface ComboItem {
  name: string
  bonus: number
}

export interface RollDetail {
  actor_name?: string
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

export interface RagHit {
  doc_id: string
  source_type: 'world_lore' | 'node_lore' | 'npc_profile' | 'history' | string
  source_label: string
  title: string
  content: string
  score: number
}

export interface AgentStepTrace {
  step_index: number
  action: Record<string, unknown>
  ok: boolean
  summary: string
  duration_ms: number
}

export interface PendingConfirmation {
  prompt: string
  suggested_input: string
}

export interface AgentTrace {
  trace_id: string
  created_at?: string
  user_input: string
  status: 'ok' | 'rule_rejected' | 'degraded_fallback' | 'model_error' | string
  fallback_used: boolean
  fallback_reason?: string | null
  retry_count: number
  validation_errors?: string[]
  step_count: number
  max_steps: number
  steps: AgentStepTrace[]
  rag_hits: RagHit[]
  pending_confirmation?: PendingConfirmation | null
  timings_ms: Record<string, number>
  total_ms: number
  model_info?: { name?: string; model?: string; base_url?: string }
}

export interface TurnResultPayload {
  action: Record<string, unknown>
  rolls: RollDetail[]
  state_changes: StateChange[]
  result: Record<string, unknown> | null
  rag_hits?: RagHit[]
  status?: string
  fallback_reason?: string | null
  step_count?: number
}

export interface FeedItem {
  id: string
  role: 'player' | 'dm' | 'system'
  text: string
  rolls?: RollDetail[]
  stateChanges?: StateChange[]
  ruleError?: string
  fallbackReason?: string | null
  ragHits?: RagHit[]
  agentTrace?: AgentTrace
  pendingConfirmation?: PendingConfirmation | null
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
    color: '#67b88f',
    badgeClass: 'bg-[#192b22]/90 text-[#98d8b7] border-[#4e8f6d]/55',
  },
  event: {
    label: '事件',
    color: '#c59f60',
    badgeClass: 'bg-[#2a2115]/90 text-[#e7ca94] border-[#c59f60]/55',
  },
  combat: {
    label: '战斗',
    color: '#cf535d',
    badgeClass: 'bg-[#2d1619]/90 text-[#f2a6ac] border-[#c2414b]/60',
  },
}

export const EVENT_TYPE_META: Record<
  EventType,
  { label: string; badgeClass: string }
> = {
  rest: {
    label: '休整事件',
    badgeClass: 'bg-[#192b22]/90 text-[#98d8b7] border-[#4e8f6d]/55',
  },
  encounter: {
    label: '遭遇事件',
    badgeClass: 'bg-[#2a2115]/90 text-[#e7ca94] border-[#c59f60]/55',
  },
  combat: {
    label: '战斗事件',
    badgeClass: 'bg-[#2d1619]/90 text-[#f2a6ac] border-[#c2414b]/60',
  },
}

export const OUTCOME_META: Record<
  CheckOutcome,
  { label: string; badgeClass: string; glowClass: string }
> = {
  critical_success: {
    label: '大成功',
    badgeClass: 'bg-[#c59f60]/25 text-[#f5dfb2] border-[#e5c78e]/75',
    glowClass: 'border-[#e5c78e]/65 bg-[#1e1810]/90 shadow-[0_0_20px_-6px_rgba(229,199,142,0.35)]',
  },
  success: {
    label: '成功',
    badgeClass: 'bg-[#3f8f6b]/20 text-[#a5dfc3] border-[#59a883]/55',
    glowClass: 'border-[#4e8f6d]/45 bg-[#131a16]/85',
  },
  hard_success: {
    label: '艰难成功',
    badgeClass: 'bg-[#4984b8]/20 text-[#b0d4f5] border-[#5f9bd1]/55',
    glowClass: 'border-[#4984b8]/45 bg-[#121820]/85',
  },
  failure: {
    label: '失败',
    badgeClass: 'bg-[#2a2520] text-[#a79c8e] border-[#5c5247]/60',
    glowClass: 'border-[#443d35]/60 bg-[#141210]/85',
  },
  critical_failure: {
    label: '大失败',
    badgeClass: 'bg-[#c2414b]/25 text-[#f6b2b8] border-[#df5e68]/70',
    glowClass: 'border-[#c2414b]/65 bg-[#211214]/90 shadow-[0_0_20px_-6px_rgba(194,65,75,0.4)]',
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
    cardClass: 'border-[#5a5045]/75 bg-gradient-to-b from-[#231f1b] to-[#181512] text-[#e5ddd0]',
    badgeClass: 'border border-[#5a5045]/60 bg-[#2b2621] text-[#bfb4a4]',
  },
  rare: {
    label: '稀有',
    cardClass: 'border-[#4d82b3]/75 bg-gradient-to-b from-[#172330] to-[#101822] text-[#d5e7f7]',
    badgeClass: 'border border-[#4d82b3]/60 bg-[#1d3247] text-[#9ec8ee]',
  },
  epic: {
    label: '史诗',
    cardClass: 'border-[#c59f60]/85 bg-gradient-to-b from-[#2a2013] to-[#1a140c] text-[#f5e3be]',
    badgeClass: 'border border-[#c59f60]/65 bg-[#3b2d19] text-[#ebd09c]',
  },
}
