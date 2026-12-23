import type {
  AgentTrace,
  CharacterProfile,
  CombatActionResponse,
  FeedItem,
  GameSnapshot,
  LLMConfigItem,
  MapGenConfig,
  TurnResultPayload,
  WorldDiagnostic,
  WorldTemplateDetail,
  WorldTemplateSummary,
  WorldValidationResult,
} from '../types/game'

interface StreamActionCallbacks {
  onTurnResult: (payload: TurnResultPayload) => void
  onNarrativeDelta: (delta: string) => void
  onAgentTrace?: (trace: AgentTrace) => void
  onCombatLog?: (entry: FeedItem) => void
  onSnapshot: (snapshot: GameSnapshot) => void
  onDone: (info: { status: string; version: number }) => void
  onError: (message: string) => void
}

async function requestJson<T>(
  url: string,
  fallbackMsg: string,
  options?: { method?: string; body?: unknown },
): Promise<T> {
  const init: RequestInit = {}
  if (options?.method) init.method = options.method
  if (options?.body !== undefined) {
    init.headers = { 'Content-Type': 'application/json' }
    init.body = JSON.stringify(options.body)
  }
  const resp = await fetch(url, init)
  if (!resp.ok) {
    const err = await resp.json().catch(() => ({}))
    throw new Error(err.detail || `${fallbackMsg} (${resp.status})`)
  }
  return resp.json() as Promise<T>
}

// ==================== 对局快照与开局 ====================

export function fetchSnapshot(): Promise<GameSnapshot> {
  return requestJson<GameSnapshot>('/api/game/snapshot', '获取世界快照失败')
}

export async function fetchHistory(limit = 200): Promise<FeedItem[]> {
  const data = await requestJson<{ history?: FeedItem[] }>(
    `/api/game/history?limit=${limit}`,
    '获取历史剧情失败',
  )
  return data.history ?? []
}

export function resetGame(): Promise<{ status: string; snapshot: GameSnapshot }> {
  return requestJson('/api/game/reset', '重置游戏失败', { method: 'POST' })
}

export function startNewGame(payload: {
  world_id: string
  character_id?: string
  player_name?: string
  allocation?: Record<string, number>
  use_random_map?: boolean
  map_config?: MapGenConfig
}): Promise<{ status: string; snapshot: GameSnapshot }> {
  return requestJson('/api/game/new', '创建新局失败', { method: 'POST', body: payload })
}

// ==================== 人物卡 CRUD ====================

export interface CharacterPreviewStats {
  base_attr: number
  total_points: number
  used_points: number
  remaining_points: number
  attributes: Record<string, number>
  max_hp: number
  max_mp: number
}

export function previewCharacterStats(
  allocation: Record<string, number>,
): Promise<CharacterPreviewStats> {
  return requestJson('/api/game/characters/preview', '获取人物卡预览数值失败', {
    method: 'POST',
    body: { allocation },
  })
}

export async function fetchCharacters(): Promise<CharacterProfile[]> {
  const data = await requestJson<{ characters?: CharacterProfile[] }>(
    '/api/game/characters',
    '获取人物卡失败',
  )
  return data.characters ?? []
}

export async function createCharacter(payload: {
  name: string
  bio: string
  allocation: Record<string, number>
}): Promise<CharacterProfile> {
  const data = await requestJson<{ character: CharacterProfile }>(
    '/api/game/characters',
    '创建人物卡失败',
    { method: 'POST', body: payload },
  )
  return data.character
}

export async function updateCharacter(
  profileId: string,
  payload: { name: string; bio: string; allocation: Record<string, number> },
): Promise<CharacterProfile> {
  const data = await requestJson<{ character: CharacterProfile }>(
    `/api/game/characters/${encodeURIComponent(profileId)}`,
    '更新人物卡失败',
    { method: 'PUT', body: payload },
  )
  return data.character
}

export async function deleteCharacter(profileId: string): Promise<void> {
  await requestJson(
    `/api/game/characters/${encodeURIComponent(profileId)}`,
    '删除人物卡失败',
    { method: 'DELETE' },
  )
}

// ==================== 世界观剧本 CRUD ====================

export async function fetchWorldsWithDiagnostics(): Promise<{
  worlds: WorldTemplateSummary[]
  diagnostics: WorldDiagnostic[]
}> {
  const data = await requestJson<{
    worlds?: WorldTemplateSummary[]
    diagnostics?: WorldDiagnostic[]
  }>('/api/game/worlds', '获取世界观剧本列表失败')
  return {
    worlds: data.worlds ?? [],
    diagnostics: data.diagnostics ?? [],
  }
}

export async function fetchWorlds(): Promise<WorldTemplateSummary[]> {
  const res = await fetchWorldsWithDiagnostics()
  return res.worlds
}

export async function fetchWorldDetail(worldId: string): Promise<WorldTemplateDetail> {
  const data = await requestJson<{
    world: WorldTemplateDetail
    instance_id?: string
    revision?: number
    content_digest?: string
  }>(
    `/api/game/worlds/${encodeURIComponent(worldId)}`,
    '获取剧本详情失败',
  )
  return {
    ...data.world,
    instance_id: data.instance_id,
    revision: data.revision,
    content_digest: data.content_digest,
  }
}

export function validateWorldTemplate(
  rawTemplate: Record<string, unknown>,
): Promise<WorldValidationResult> {
  return requestJson('/api/game/worlds/validate', '试跑校验失败', {
    method: 'POST',
    body: rawTemplate,
  })
}

export function uploadWorldTemplate(
  rawTemplate: Record<string, unknown>,
  options?: { replace?: boolean },
): Promise<{ status: string; world: WorldTemplateSummary }> {
  const suffix = options?.replace ? '?replace=true' : ''
  return requestJson(`/api/game/worlds/upload${suffix}`, '保存剧本失败', {
    method: 'POST',
    body: rawTemplate,
  })
}

export async function patchWorldTemplate(
  worldId: string,
  patch: Record<string, unknown>,
): Promise<WorldTemplateDetail> {
  const data = await requestJson<{
    world: WorldTemplateDetail
    instance_id?: string
    revision?: number
    content_digest?: string
  }>(`/api/game/worlds/${encodeURIComponent(worldId)}`, '局部更新剧本失败', {
    method: 'PATCH',
    body: patch,
  })
  return {
    ...data.world,
    instance_id: data.instance_id,
    revision: data.revision,
    content_digest: data.content_digest,
  }
}

export async function updateWorldTemplate(
  worldId: string,
  rawTemplate: Record<string, unknown>,
): Promise<WorldTemplateDetail> {
  const data = await requestJson<{
    world: WorldTemplateDetail
    instance_id?: string
    revision?: number
    content_digest?: string
  }>(
    `/api/game/worlds/${encodeURIComponent(worldId)}`,
    '更新剧本失败',
    { method: 'PUT', body: rawTemplate },
  )
  return {
    ...data.world,
    instance_id: data.instance_id,
    revision: data.revision,
    content_digest: data.content_digest,
  }
}

export function submitScenarioChoice(payload: {
  run_id: string
  expected_version: number
  event_id: string
  choice_id: string
}): Promise<{
  result: Record<string, unknown>
  rolls: unknown[]
  state_changes: Array<{
    scope: 'world' | 'entity' | 'attribute'
    entity_id?: string
    entity_name?: string
    field: string
    before: unknown
    after: unknown
    delta?: number
  }>
  scenario_log?: FeedItem | null
  snapshot: GameSnapshot
}> {
  return requestJson('/api/game/scenario/choice', '提交剧情选择失败', {
    method: 'POST',
    body: payload,
  })
}

export async function deleteWorldTemplate(worldId: string): Promise<void> {
  await requestJson(
    `/api/game/worlds/${encodeURIComponent(worldId)}`,
    '删除剧本失败',
    { method: 'DELETE' },
  )
}

// ==================== 世界书 / RAG Lorebook CRUD ====================

export interface LoreChunkItem {
  chunk_id: string
  doc_name: string
  title: string
  content: string
  visibility: 'public' | 'gm_only'
  embedding_model: string
  embedding_dim: number
  updated_at: string
}

export function fetchWorldLore(worldId: string): Promise<{
  world_id: string
  chunks: LoreChunkItem[]
}> {
  return requestJson(
    `/api/game/worlds/${encodeURIComponent(worldId)}/lore`,
    '获取世界书失败',
  )
}

export function upsertWorldLore(
  worldId: string,
  payload: {
    doc_name: string
    content: string
    visibility: 'public' | 'gm_only'
  },
): Promise<{
  world_id: string
  doc_name: string
  chunk_count: number
  embedded: boolean
  embedding_model: string
}> {
  return requestJson(
    `/api/game/worlds/${encodeURIComponent(worldId)}/lore`,
    '保存世界书失败',
    { method: 'POST', body: payload },
  )
}

export function deleteWorldLore(
  worldId: string,
  docName?: string,
): Promise<{ world_id: string; doc_name: string | null; deleted_count: number }> {
  const qs = docName ? `?doc_name=${encodeURIComponent(docName)}` : ''
  return requestJson(
    `/api/game/worlds/${encodeURIComponent(worldId)}/lore${qs}`,
    '删除世界书失败',
    { method: 'DELETE' },
  )
}

// ==================== LLM 配置 CRUD & 切换 ====================

export function fetchLLMConfigs(): Promise<{
  configs: LLMConfigItem[]
  active_config: LLMConfigItem | null
}> {
  return requestJson('/api/llm/configs', '获取 LLM 配置失败')
}

export async function createLLMConfig(payload: {
  name: string
  base_url: string
  model: string
  api_key: string
  temperature: number
  is_active?: boolean
}): Promise<LLMConfigItem> {
  const data = await requestJson<{ config: LLMConfigItem }>(
    '/api/llm/configs',
    '新增 LLM 配置失败',
    { method: 'POST', body: payload },
  )
  return data.config
}

export async function updateLLMConfig(
  configId: string,
  payload: {
    name: string
    base_url: string
    model: string
    api_key?: string
    temperature: number
  },
): Promise<LLMConfigItem> {
  const data = await requestJson<{ config: LLMConfigItem }>(
    `/api/llm/configs/${encodeURIComponent(configId)}`,
    '更新 LLM 配置失败',
    { method: 'PUT', body: payload },
  )
  return data.config
}

export async function activateLLMConfig(configId: string): Promise<LLMConfigItem> {
  const data = await requestJson<{ config: LLMConfigItem }>(
    `/api/llm/configs/${encodeURIComponent(configId)}/activate`,
    '切换 LLM 失败',
    { method: 'POST' },
  )
  return data.config
}

export async function deleteLLMConfig(configId: string): Promise<void> {
  await requestJson(
    `/api/llm/configs/${encodeURIComponent(configId)}`,
    '删除 LLM 配置失败',
    { method: 'DELETE' },
  )
}

export interface NarratorPromptPayload {
  prompt: string
  default_prompt: string
  is_custom: boolean
}

export function fetchNarratorPrompt(): Promise<NarratorPromptPayload> {
  return requestJson('/api/llm/narrator-prompt', '获取叙事提示词失败')
}

export function saveNarratorPrompt(prompt: string): Promise<NarratorPromptPayload> {
  return requestJson('/api/llm/narrator-prompt', '保存叙事提示词失败', {
    method: 'PUT',
    body: { prompt },
  })
}

export function resetNarratorPrompt(): Promise<NarratorPromptPayload> {
  return requestJson('/api/llm/narrator-prompt/reset', '恢复默认提示词失败', {
    method: 'POST',
  })
}

// ==================== 塔科夫式物品栏、战利品、战斗与事件 ====================

export async function placeLootItem(payload: {
  item_id: string
  x: number
  y: number
  rotated: boolean
  rotation?: number
}): Promise<GameSnapshot> {
  const data = await requestJson<{ snapshot: GameSnapshot }>(
    '/api/game/inventory/loot/place',
    '放入物品栏失败',
    { method: 'POST', body: payload },
  )
  return data.snapshot
}

export async function moveInventoryItem(payload: {
  item_id: string
  x: number
  y: number
  rotated: boolean
  rotation?: number
}): Promise<GameSnapshot> {
  const data = await requestJson<{ snapshot: GameSnapshot }>(
    '/api/game/inventory/move',
    '移动物品失败',
    { method: 'POST', body: payload },
  )
  return data.snapshot
}

export async function sortInventory(): Promise<GameSnapshot> {
  const data = await requestJson<{ snapshot: GameSnapshot }>(
    '/api/game/inventory/sort',
    '整理物品栏失败',
    { method: 'POST' },
  )
  return data.snapshot
}

export async function deleteInventoryItem(itemId: string): Promise<GameSnapshot> {
  const data = await requestJson<{ snapshot: GameSnapshot }>(
    `/api/game/inventory/items/${encodeURIComponent(itemId)}`,
    '删除物品失败',
    { method: 'DELETE' },
  )
  return data.snapshot
}

export function combatUseItem(itemId: string): Promise<CombatActionResponse> {
  return requestJson('/api/game/inventory/use', '使用道具失败', {
    method: 'POST',
    body: { item_id: itemId },
  })
}

export async function useInventoryItem(itemId: string): Promise<GameSnapshot> {
  const data = await combatUseItem(itemId)
  return data.snapshot
}

export function combatAttack(payload: {
  target_id: string
  attr_name: 'strength' | 'dexterity' | 'intelligence'
}): Promise<CombatActionResponse> {
  return requestJson('/api/game/combat/attack', '发动攻击失败', {
    method: 'POST',
    body: payload,
  })
}

export function combatCastSkill(payload: {
  skill_id: string
  target_id?: string | null
}): Promise<CombatActionResponse> {
  return requestJson('/api/game/skill', '释放技能失败', {
    method: 'POST',
    body: payload,
  })
}

export function combatDefend(): Promise<CombatActionResponse> {
  return requestJson('/api/game/combat/defend', '防守架势失败', {
    method: 'POST',
  })
}

export function buyShopOffer(offerId: string): Promise<{
  result: Record<string, unknown>
  rolls: CombatActionResponse['rolls']
  state_changes: CombatActionResponse['state_changes']
  shop_log?: FeedItem | null
  snapshot: GameSnapshot
}> {
  return requestJson('/api/game/shop/buy', '购买商品失败', {
    method: 'POST',
    body: { offer_id: offerId },
  })
}

export function leaveShop(): Promise<{
  result: Record<string, unknown>
  rolls: CombatActionResponse['rolls']
  state_changes: CombatActionResponse['state_changes']
  shop_log?: FeedItem | null
  snapshot: GameSnapshot
}> {
  return requestJson('/api/game/shop/leave', '离开行商失败', {
    method: 'POST',
  })
}

export function pickTreasure(itemId?: string | null): Promise<{
  result: Record<string, unknown>
  rolls: CombatActionResponse['rolls']
  state_changes: CombatActionResponse['state_changes']
  treasure_log?: FeedItem | null
  snapshot: GameSnapshot
}> {
  return requestJson('/api/game/treasure/pick', '选取遗物失败', {
    method: 'POST',
    body: { item_id: itemId ?? null },
  })
}

export function pickSkillReward(payload: {
  skill_id?: string | null
  replace_skill_id?: string | null
}): Promise<{ summary: string; snapshot: GameSnapshot }> {
  return requestJson('/api/game/skills/reward/pick', '选择技能奖励失败', {
    method: 'POST',
    body: {
      skill_id: payload.skill_id ?? null,
      replace_skill_id: payload.replace_skill_id ?? null,
    },
  })
}

export function moveToNode(targetNodeId: string): Promise<{
  result: Record<string, unknown>
  rolls: CombatActionResponse['rolls']
  state_changes: CombatActionResponse['state_changes']
  move_log?: FeedItem | null
  snapshot: GameSnapshot
}> {
  return requestJson('/api/game/move', '移动节点失败', {
    method: 'POST',
    body: { target_node_id: targetNodeId },
  })
}

export function submitEventChoice(choiceId: string): Promise<{
  result: Record<string, unknown>
  rolls: CombatActionResponse['rolls']
  state_changes: CombatActionResponse['state_changes']
  event_log?: FeedItem | null
  snapshot: GameSnapshot
}> {
  return requestJson('/api/game/event/choice', '执行事件方案失败', {
    method: 'POST',
    body: { choice_id: choiceId },
  })
}

export function submitTownAction(
  actionType: 'camp_rest' | 'resupply' | 'calm_mind' | 'upgrade_skill' | 'leave_town',
  skillId?: string | null,
): Promise<{
  result: Record<string, unknown>
  rolls: CombatActionResponse['rolls']
  state_changes: CombatActionResponse['state_changes']
  town_log?: FeedItem | null
  snapshot: GameSnapshot
}> {
  return requestJson('/api/game/town/action', '执行城镇整备失败', {
    method: 'POST',
    body: { action_type: actionType, skill_id: skillId ?? null },
  })
}

export async function discardLootItem(itemId: string): Promise<GameSnapshot> {
  const data = await requestJson<{ snapshot: GameSnapshot }>(
    `/api/game/inventory/loot/${encodeURIComponent(itemId)}`,
    '丢弃战利品失败',
    { method: 'DELETE' },
  )
  return data.snapshot
}

export async function clearPendingLoot(): Promise<GameSnapshot> {
  const data = await requestJson<{ snapshot: GameSnapshot }>(
    '/api/game/inventory/loot/clear',
    '放弃战利品失败',
    { method: 'POST' },
  )
  return data.snapshot
}

export async function learnPendingSkill(payload: {
  skill_id: string
  replace_skill_id?: string | null
}): Promise<GameSnapshot> {
  const data = await requestJson<{ snapshot: GameSnapshot }>(
    '/api/game/skills/learn',
    '习得技能失败',
    { method: 'POST', body: payload },
  )
  return data.snapshot
}

export async function discardPendingSkill(skillId: string): Promise<GameSnapshot> {
  const data = await requestJson<{ snapshot: GameSnapshot }>(
    `/api/game/skills/pending/${encodeURIComponent(skillId)}`,
    '放弃技能失败',
    { method: 'DELETE' },
  )
  return data.snapshot
}

export async function fetchSuggestions(recentNarrative = ''): Promise<string[]> {
  const data = await requestJson<{ suggestions?: string[] }>(
    '/api/chat/suggestions',
    '获取行动灵感失败',
    { method: 'POST', body: { recent_narrative: recentNarrative } },
  )
  return data.suggestions ?? []
}

// ==================== SSE 动作流 ====================

export async function streamAction(
  userInput: string,
  callbacks: StreamActionCallbacks,
  options?: { compactLog?: boolean },
): Promise<void> {
  const resp = await fetch('/api/chat/action', {
    method: 'POST',
    headers: {
      'Content-Type': 'application/json',
      Accept: 'text/event-stream',
    },
    body: JSON.stringify({
      user_input: userInput,
      compact_log: Boolean(options?.compactLog),
    }),
  })

  if (!resp.ok || !resp.body) {
    throw new Error(`动作提交失败 (${resp.status})`)
  }

  const reader = resp.body.getReader()
  const decoder = new TextDecoder('utf-8')
  let buffer = ''

  const dispatchBlock = (block: string) => {
    const lines = block.split(/\r?\n/)
    let eventName = 'message'
    const dataLines: string[] = []

    for (const line of lines) {
      if (line.startsWith('event:')) {
        eventName = line.slice(6).trim()
      } else if (line.startsWith('data:')) {
        dataLines.push(line.slice(5).trim())
      }
    }

    if (dataLines.length === 0) return
    const rawData = dataLines.join('\n')

    try {
      const parsed = JSON.parse(rawData)
      if (eventName === 'turn_result') {
        callbacks.onTurnResult(parsed as TurnResultPayload)
      } else if (eventName === 'narrative_delta') {
        callbacks.onNarrativeDelta(parsed.delta ?? '')
      } else if (eventName === 'agent_trace') {
        callbacks.onAgentTrace?.(parsed as AgentTrace)
      } else if (eventName === 'combat_log') {
        callbacks.onCombatLog?.(parsed as FeedItem)
      } else if (eventName === 'snapshot') {
        callbacks.onSnapshot(parsed as GameSnapshot)
      } else if (eventName === 'done') {
        callbacks.onDone(parsed)
      } else if (eventName === 'error') {
        callbacks.onError(parsed.message ?? '未知服务端错误')
      }
    } catch {
      // 忽略心跳或非 JSON 注释帧
    }
  }

  while (true) {
    const { done, value } = await reader.read()
    if (done) break

    buffer += decoder.decode(value, { stream: true })
    const parts = buffer.split(/\r?\n\r?\n/)
    buffer = parts.pop() ?? ''

    for (const part of parts) {
      if (part.trim()) {
        dispatchBlock(part)
      }
    }
  }

  if (buffer.trim()) {
    dispatchBlock(buffer)
  }
}
