import type {
  AgentTrace,
  CharacterProfile,
  FeedItem,
  GameSnapshot,
  LLMConfigItem,
  MapGenConfig,
  RagHit,
  TurnResultPayload,
  WorldTemplateDetail,
  WorldTemplateSummary,
} from '../types/game'

export interface StreamActionCallbacks {
  onTurnResult: (payload: TurnResultPayload) => void
  onNarrativeDelta: (delta: string) => void
  onAgentTrace?: (trace: AgentTrace) => void
  onSnapshot: (snapshot: GameSnapshot) => void
  onSuggestions?: (suggestions: string[]) => void
  onDone: (info: { status: string; version: number }) => void
  onError: (message: string) => void
}

async function parseJsonOrThrow(resp: Response, fallbackMsg: string) {
  if (!resp.ok) {
    const err = await resp.json().catch(() => ({}))
    throw new Error(err.detail || `${fallbackMsg} (${resp.status})`)
  }
  return resp.json()
}

// ==================== 对局快照与开局 ====================

export async function fetchSnapshot(): Promise<GameSnapshot> {
  const resp = await fetch('/api/game/snapshot')
  return parseJsonOrThrow(resp, '获取世界快照失败')
}

export async function fetchHistory(limit = 200): Promise<FeedItem[]> {
  const resp = await fetch(`/api/game/history?limit=${limit}`)
  const data = await parseJsonOrThrow(resp, '获取历史剧情失败')
  return data.history ?? []
}

export async function fetchAgentTraces(limit = 30): Promise<AgentTrace[]> {
  const resp = await fetch(`/api/game/traces?limit=${limit}`)
  const data = await parseJsonOrThrow(resp, '获取 Agent 追踪记录失败')
  return data.traces ?? []
}

export async function searchRagKnowledge(query: string, topK = 4): Promise<RagHit[]> {
  const resp = await fetch(
    `/api/game/rag/search?q=${encodeURIComponent(query)}&top_k=${topK}`,
  )
  const data = await parseJsonOrThrow(resp, 'RAG 检索失败')
  return data.hits ?? []
}

export async function resetGame(): Promise<{ status: string; snapshot: GameSnapshot }> {
  const resp = await fetch('/api/game/reset', { method: 'POST' })
  return parseJsonOrThrow(resp, '重置游戏失败')
}

export async function startNewGame(payload: {
  world_id: string
  character_id?: string
  player_name?: string
  allocation?: Record<string, number>
  use_random_map?: boolean
  map_config?: MapGenConfig
}): Promise<{ status: string; snapshot: GameSnapshot }> {
  const resp = await fetch('/api/game/new', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(payload),
  })
  return parseJsonOrThrow(resp, '创建新局失败')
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

export async function previewCharacterStats(
  allocation: Record<string, number>,
): Promise<CharacterPreviewStats> {
  const resp = await fetch('/api/game/characters/preview', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ allocation }),
  })
  return parseJsonOrThrow(resp, '获取人物卡预览数值失败')
}

export async function fetchCharacters(): Promise<CharacterProfile[]> {
  const resp = await fetch('/api/game/characters')
  const data = await parseJsonOrThrow(resp, '获取人物卡失败')
  return data.characters ?? []
}

export async function createCharacter(payload: {
  name: string
  bio: string
  allocation: Record<string, number>
}): Promise<CharacterProfile> {
  const resp = await fetch('/api/game/characters', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(payload),
  })
  const data = await parseJsonOrThrow(resp, '创建人物卡失败')
  return data.character
}

export async function updateCharacter(
  profileId: string,
  payload: { name: string; bio: string; allocation: Record<string, number> },
): Promise<CharacterProfile> {
  const resp = await fetch(`/api/game/characters/${encodeURIComponent(profileId)}`, {
    method: 'PUT',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(payload),
  })
  const data = await parseJsonOrThrow(resp, '更新人物卡失败')
  return data.character
}

export async function deleteCharacter(profileId: string): Promise<void> {
  const resp = await fetch(`/api/game/characters/${encodeURIComponent(profileId)}`, {
    method: 'DELETE',
  })
  await parseJsonOrThrow(resp, '删除人物卡失败')
}

// ==================== 世界观剧本 CRUD ====================

export async function fetchWorlds(): Promise<WorldTemplateSummary[]> {
  const resp = await fetch('/api/game/worlds')
  const data = await parseJsonOrThrow(resp, '获取世界观剧本列表失败')
  return data.worlds ?? []
}

export async function fetchWorldDetail(worldId: string): Promise<WorldTemplateDetail> {
  const resp = await fetch(`/api/game/worlds/${encodeURIComponent(worldId)}`)
  const data = await parseJsonOrThrow(resp, '获取剧本详情失败')
  return data.world
}

export async function uploadWorldTemplate(
  rawTemplate: Record<string, unknown>,
): Promise<{ status: string; world: WorldTemplateSummary }> {
  const resp = await fetch('/api/game/worlds/upload', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(rawTemplate),
  })
  return parseJsonOrThrow(resp, '保存剧本失败')
}

export async function updateWorldTemplate(
  worldId: string,
  rawTemplate: Record<string, unknown>,
): Promise<WorldTemplateDetail> {
  const resp = await fetch(`/api/game/worlds/${encodeURIComponent(worldId)}`, {
    method: 'PUT',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(rawTemplate),
  })
  const data = await parseJsonOrThrow(resp, '更新剧本失败')
  return data.world
}

export async function deleteWorldTemplate(worldId: string): Promise<void> {
  const resp = await fetch(`/api/game/worlds/${encodeURIComponent(worldId)}`, {
    method: 'DELETE',
  })
  await parseJsonOrThrow(resp, '删除剧本失败')
}

// ==================== LLM 配置 CRUD & 切换 ====================

export async function fetchLLMConfigs(): Promise<{
  configs: LLMConfigItem[]
  active_config: LLMConfigItem | null
}> {
  const resp = await fetch('/api/llm/configs')
  return parseJsonOrThrow(resp, '获取 LLM 配置失败')
}

export async function createLLMConfig(payload: {
  name: string
  base_url: string
  model: string
  api_key: string
  temperature: number
  is_active?: boolean
}): Promise<LLMConfigItem> {
  const resp = await fetch('/api/llm/configs', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(payload),
  })
  const data = await parseJsonOrThrow(resp, '新增 LLM 配置失败')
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
  const resp = await fetch(`/api/llm/configs/${encodeURIComponent(configId)}`, {
    method: 'PUT',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(payload),
  })
  const data = await parseJsonOrThrow(resp, '更新 LLM 配置失败')
  return data.config
}

export async function activateLLMConfig(configId: string): Promise<LLMConfigItem> {
  const resp = await fetch(`/api/llm/configs/${encodeURIComponent(configId)}/activate`, {
    method: 'POST',
  })
  const data = await parseJsonOrThrow(resp, '切换 LLM 失败')
  return data.config
}

export async function deleteLLMConfig(configId: string): Promise<void> {
  const resp = await fetch(`/api/llm/configs/${encodeURIComponent(configId)}`, {
    method: 'DELETE',
  })
  await parseJsonOrThrow(resp, '删除 LLM 配置失败')
}

export async function fetchNarratorPrompt(): Promise<{
  prompt: string
  default_prompt: string
  is_custom: boolean
}> {
  const resp = await fetch('/api/llm/narrator-prompt')
  return parseJsonOrThrow(resp, '获取叙事提示词失败')
}

export async function saveNarratorPrompt(prompt: string): Promise<{
  prompt: string
  default_prompt: string
  is_custom: boolean
}> {
  const resp = await fetch('/api/llm/narrator-prompt', {
    method: 'PUT',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ prompt }),
  })
  return parseJsonOrThrow(resp, '保存叙事提示词失败')
}

export async function resetNarratorPrompt(): Promise<{
  prompt: string
  default_prompt: string
  is_custom: boolean
}> {
  const resp = await fetch('/api/llm/narrator-prompt/reset', { method: 'POST' })
  return parseJsonOrThrow(resp, '恢复默认提示词失败')
}

// ==================== 塔科夫式物品栏 & 战利品 ====================

export async function placeLootItem(payload: {
  item_id: string
  x: number
  y: number
  rotated: boolean
}): Promise<GameSnapshot> {
  const resp = await fetch('/api/game/inventory/loot/place', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(payload),
  })
  const data = await parseJsonOrThrow(resp, '放入物品栏失败')
  return data.snapshot
}

export async function moveInventoryItem(payload: {
  item_id: string
  x: number
  y: number
  rotated: boolean
}): Promise<GameSnapshot> {
  const resp = await fetch('/api/game/inventory/move', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(payload),
  })
  const data = await parseJsonOrThrow(resp, '移动物品失败')
  return data.snapshot
}

export async function deleteInventoryItem(itemId: string): Promise<GameSnapshot> {
  const resp = await fetch(`/api/game/inventory/items/${encodeURIComponent(itemId)}`, {
    method: 'DELETE',
  })
  const data = await parseJsonOrThrow(resp, '删除物品失败')
  return data.snapshot
}

export async function discardLootItem(itemId: string): Promise<GameSnapshot> {
  const resp = await fetch(`/api/game/inventory/loot/${encodeURIComponent(itemId)}`, {
    method: 'DELETE',
  })
  const data = await parseJsonOrThrow(resp, '丢弃战利品失败')
  return data.snapshot
}

export async function clearPendingLoot(): Promise<GameSnapshot> {
  const resp = await fetch('/api/game/inventory/loot/clear', { method: 'POST' })
  const data = await parseJsonOrThrow(resp, '放弃战利品失败')
  return data.snapshot
}

export async function learnPendingSkill(payload: {
  skill_id: string
  replace_skill_id?: string | null
}): Promise<GameSnapshot> {
  const resp = await fetch('/api/game/skills/learn', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(payload),
  })
  const data = await parseJsonOrThrow(resp, '习得技能失败')
  return data.snapshot
}

export async function discardPendingSkill(skillId: string): Promise<GameSnapshot> {
  const resp = await fetch(`/api/game/skills/pending/${encodeURIComponent(skillId)}`, {
    method: 'DELETE',
  })
  const data = await parseJsonOrThrow(resp, '放弃技能失败')
  return data.snapshot
}

export async function fetchSuggestions(recentNarrative = ''): Promise<string[]> {
  const resp = await fetch('/api/chat/suggestions', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ recent_narrative: recentNarrative }),
  })
  const data = await parseJsonOrThrow(resp, '获取行动灵感失败')
  return data.suggestions ?? []
}

// ==================== SSE 动作流 ====================

export async function streamAction(
  userInput: string,
  callbacks: StreamActionCallbacks,
): Promise<void> {
  const resp = await fetch('/api/chat/action', {
    method: 'POST',
    headers: {
      'Content-Type': 'application/json',
      Accept: 'text/event-stream',
    },
    body: JSON.stringify({ user_input: userInput }),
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
      } else if (eventName === 'snapshot') {
        callbacks.onSnapshot(parsed as GameSnapshot)
      } else if (eventName === 'suggestions') {
        callbacks.onSuggestions?.(parsed.suggestions ?? [])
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
