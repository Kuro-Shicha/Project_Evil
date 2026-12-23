export type NodeType = 'town' | 'event' | 'combat' | 'shop' | 'treasure'

export type EventType = 'combat' | 'encounter' | 'rest' | 'shop' | 'treasure'

export type RiskLevel = 'safe' | 'normal' | 'elite' | 'boss'

export type RewardHint = 'none' | 'rest' | 'supply' | 'loot' | 'rare_loot'

export interface EventChoice {
  choice_id: string
  label: string
  description: string
  choice_type: 'check' | 'cost' | 'retreat'
  attr_name?: AttrKey | null
  difficulty_mod: number
  supply_cost: number
  stress_delta_on_fail: number
  hp_loss_on_fail: number
  reward_type: 'loot' | 'rare_loot' | 'supply' | 'heal' | 'calm' | 'bypass'
  success_preview: string
  failure_preview: string
}

export interface EnemyIntent {
  action_type: 'power_attack' | 'agile_strike' | 'spell_cast' | 'intimidate' | 'guard_recover'
  label: string
  attr_name: string
  estimated_damage: number
  summary: string
}

export interface ShopOffer {
  offer_id: string
  kind: 'item' | 'supply' | 'cleanse' | 'extra_dice'
  label: string
  description: string
  price: number
  purchased: boolean
  item?: Item | null
}

export interface NodeEvent {
  event_id: string
  event_type: EventType
  title: string
  description: string
  resolved: boolean
  choices?: EventChoice[]
  shop_offers?: ShopOffer[]
  treasure_choices?: Item[]
  resolution_summary?: string | null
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
  shape?: number[][]
  modifiers: Record<string, number>
  item_type?: 'gear' | 'consumable' | 'key'
  heal_hp?: number
  heal_mp?: number
  key_tag?: string | null
  icon?: number[][]
}

export type SkillSynergyRole = 'setup' | 'detonate' | 'echo' | 'sustain'

export const SYNERGY_ROLE_META: Record<
  SkillSynergyRole,
  { label: string; hint: string; badgeClass: string }
> = {
  setup: {
    label: '起手挂印',
    hint: '施加减益印记，为引爆技能铺路',
    badgeClass: 'bg-[#ffec27] text-[#1a1c2c]',
  },
  detonate: {
    label: '引爆×1.5',
    hint: '攻击带减益目标伤害×1.5、难度-8并返4MP',
    badgeClass: 'bg-[#ff004d] text-white',
  },
  echo: {
    label: '连携追击',
    hint: '接在其他技能后耗蓝减半、伤害+35%、减其他技能冷却',
    badgeClass: 'bg-[#29adff] text-[#1a1c2c]',
  },
  sustain: {
    label: '共鸣续航',
    hint: '连携或已有增益时额外+6MP并延长增益1回合',
    badgeClass: 'bg-[#00e436] text-[#1a1c2c]',
  },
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
  synergy_role?: SkillSynergyRole
  cooldown?: number
  current_cooldown?: number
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
  rotation?: number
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
  gold?: number
  supplies?: number
  max_supplies?: number
  stress?: number
  max_stress?: number
  is_alive: boolean
  extra_dice: number[]
  status_effects: StatusEffect[]
  skills?: Skill[]
  pending_skills?: Skill[]
  skill_reward_choices?: Skill[]
  next_intent?: EnemyIntent | null
  combat_item_used_this_turn?: boolean
  last_skill_id?: string | null
  inventory?: InventoryGrid
}

export interface MapNode {
  node_id: string
  node_name: string
  node_type: NodeType
  description: string
  difficulty: number
  risk_level?: RiskLevel
  reward_hint?: RewardHint
  supply_cost?: number
  special_tag?: string | null
  town_services_used?: number
  town_services_limit?: number
  neighbor_nodes: string[]
  enemy_ids: string[]
  visited: boolean
  event_resolved?: boolean
  active_event?: NodeEvent | null
  layer?: number
  is_boss_node?: boolean
  content_generated?: boolean
  is_locked?: boolean
  required_key?: string | null
}

export interface NeighborInfo {
  node_id: string
  node_name: string
  node_type: NodeType
  risk_level?: RiskLevel
  reward_hint?: RewardHint
  supply_cost?: number
  special_tag?: string | null
  visited?: boolean
  is_boss_node?: boolean
  is_locked?: boolean
  required_key?: string | null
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

export interface ScenarioChoice {
  id: string
  label: string
  description?: string
  set_flags?: string[]
}

export interface ScenarioEvent {
  id: string
  anchor: string
  title: string
  description?: string
  choices: ScenarioChoice[]
}

export interface ScenarioQuest {
  id: string
  title: string
  description?: string
  all_of: string[]
}

export interface ScenarioEnding {
  id: string
  label: string
  description?: string
  trigger: 'before_final' | 'boss_cleared'
  all_of: string[]
}

export interface ScenarioConfig {
  schema_version: 1
  flags: string[]
  events: ScenarioEvent[]
  quests: ScenarioQuest[]
  endings: ScenarioEnding[]
}

export interface PublicScenarioPendingEvent {
  event_id: string
  title: string
  description: string
  is_ending: boolean
  choices: Array<{
    id: string
    label: string
    description?: string
  }>
}

export interface PublicScenarioQuest {
  id: string
  title: string
  description?: string
  status: 'active' | 'completed' | 'missed'
}

export interface PublicScenarioEnding {
  id: string
  label: string
  description?: string
  trigger: 'before_final' | 'boss_cleared'
}

export interface PublicScenarioState {
  schema_version: number
  quests: PublicScenarioQuest[]
  pending_event: PublicScenarioPendingEvent | null
  final_ending: PublicScenarioEnding | null
  key_choices: Array<{
    event_id: string
    event_title: string
    choice_id: string
    choice_label: string
  }>
}

export interface WorldDiagnostic {
  filename: string
  error: string
}

export interface WorldValidationResult {
  valid: boolean
  unverified: boolean
  errors: Array<{ path: string; message: string }>
  warnings: string[]
  routes: Array<{
    ending_id: string
    ending_label: string
    trigger: string
    steps: string[]
  }>
  counterexamples: Array<{
    node_id: string
    cause: string
    steps: string[]
    message: string
  }>
  flag_sources: Record<string, string[]>
}

export interface WorldMeta {
  world_id?: string
  title?: string
  genre?: string
  background_prompt?: string
  goal?: string
  map_config?: MapGenConfig
  run_id?: string
  instance_id?: string
  revision?: number
  has_scenario?: boolean
}

export interface WorldTemplateSummary {
  world_id: string
  title: string
  genre: string
  goal: string
  node_count: number
  enemy_count: number
  has_scenario?: boolean
  has_static_map?: boolean
  instance_id?: string
  revision?: number
  content_digest?: string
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
  scenario?: ScenarioConfig | null
  instance_id?: string
  revision?: number
  content_digest?: string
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
  risk_level?: RiskLevel
  reward_hint?: RewardHint
  supply_cost?: number
  special_tag?: string | null
  neighbor_nodes: string[]
  visited: boolean
  event_resolved?: boolean
  active_event_type?: EventType | null
  layer?: number
  is_boss_node?: boolean
  content_generated?: boolean
  is_locked?: boolean
  required_key?: string | null
}

export interface GameSnapshot {
  world: WorldState
  run_id?: string
  instance_id?: string
  revision?: number
  world_meta?: WorldMeta
  game_status?: 'playing' | 'victory' | 'defeat'
  scenario?: PublicScenarioState | null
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
  role: 'player' | 'dm' | 'system' | 'combat'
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

export interface CombatActionResponse {
  result: Record<string, unknown>
  rolls: RollDetail[]
  state_changes: StateChange[]
  combat_log?: FeedItem | null
  snapshot: GameSnapshot
}

export interface CombatTurnEntry {
  id: string
  round: number
  playerInput: string
  narrative: string
  streaming?: boolean
  summary: string
  rolls: RollDetail[]
  stateChanges: StateChange[]
  ruleError?: string
  fallbackReason?: string | null
  result: Record<string, unknown>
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

export const EVENT_TYPE_META: Record<EventType, { label: string }> = {
  rest: { label: '营火整备' },
  encounter: { label: '不期而遇' },
  combat: { label: '战斗遭遇' },
  shop: { label: '诡意行商' },
  treasure: { label: '遗物宝箱' },
}

export const OUTCOME_META: Record<CheckOutcome, { label: string }> = {
  critical_success: { label: '大成功' },
  success: { label: '成功' },
  hard_success: { label: '艰难成功' },
  failure: { label: '失败' },
  critical_failure: { label: '大失败' },
}

export const COMBO_LABELS: Record<string, string> = {
  all_same: '全同点（豹子）',
  sequence: '三连顺子',
}

export const RARITY_META: Record<ItemRarity, { label: string; badgeClass: string }> = {
  common: {
    label: '普通',
    badgeClass: 'border-2 bg-[#f4f4f4] text-[#1a1c2c] border-[#1a1c2c]',
  },
  rare: {
    label: '稀有',
    badgeClass: 'border-2 bg-[#29adff] text-[#1a1c2c] border-[#1a1c2c]',
  },
  epic: {
    label: '史诗',
    badgeClass: 'border-2 bg-[#ffec27] text-[#1a1c2c] border-[#1a1c2c]',
  },
}
