import { defineStore } from 'pinia'
import { computed, ref } from 'vue'
import {
  activateLLMConfig,
  clearPendingLoot,
  createCharacter,
  createLLMConfig,
  deleteCharacter,
  deleteInventoryItem,
  deleteLLMConfig,
  deleteWorldTemplate,
  discardLootItem,
  discardPendingSkill,
  fetchCharacters,
  fetchHistory,
  fetchLLMConfigs,
  fetchSnapshot,
  fetchSuggestions,
  fetchWorlds,
  learnPendingSkill,
  moveInventoryItem,
  placeLootItem,
  resetGame,
  startNewGame,
  streamAction,
  updateCharacter,
  updateLLMConfig,
  updateWorldTemplate,
  uploadWorldTemplate,
} from '../api/client'
import type {
  CharacterProfile,
  FeedItem,
  GameSnapshot,
  Item,
  LLMConfigItem,
  MapGenConfig,
  TurnResultPayload,
  WorldTemplateSummary,
} from '../types/game'

function nowTime(): string {
  return new Date().toLocaleTimeString('zh-CN', {
    hour: '2-digit',
    minute: '2-digit',
    second: '2-digit',
  })
}

export const useGameStore = defineStore('game', () => {
  const activeView = ref<'home' | 'play'>('home')

  const snapshot = ref<GameSnapshot | null>(null)
  const worlds = ref<WorldTemplateSummary[]>([])
  const characters = ref<CharacterProfile[]>([])
  const llmConfigs = ref<LLMConfigItem[]>([])

  const feed = ref<FeedItem[]>([])
  const suggestions = ref<string[]>([])
  const isLoadingSuggestions = ref(false)
  const isStreaming = ref(false)
  const isLoading = ref(false)
  const connectionError = ref<string | null>(null)
  const inventoryError = ref<string | null>(null)

  // 供 Phaser 3 游戏舞台监听的实时视觉特效信号
  const lastTurnFx = ref<{
    seq: number
    rolls: TurnResultPayload['rolls']
    stateChanges: TurnResultPayload['state_changes']
    ruleError?: string
  } | null>(null)

  // 共享拖拽状态：支持从战利品弹窗拖入背包格子 + 拖拽中按 R 键旋转
  const draggingItem = ref<{
    source: 'loot' | 'inventory'
    item: Item
    rotated: boolean
  } | null>(null)

  const activeLLM = computed(
    () => llmConfigs.value.find((c) => c.is_active) ?? null,
  )

  async function bootstrap() {
    isLoading.value = true
    connectionError.value = null
    try {
      const [snap, history, worldList, charList, llmData] = await Promise.all([
        fetchSnapshot(),
        fetchHistory().catch(() => [] as FeedItem[]),
        fetchWorlds(),
        fetchCharacters(),
        fetchLLMConfigs(),
      ])
      snapshot.value = snap
      worlds.value = worldList
      characters.value = charList
      llmConfigs.value = llmData.configs

      if (history.length > 0) {
        feed.value = history
      } else if (feed.value.length === 0 && snap.current_node) {
        const evt = snap.current_node.active_event
        const introText = evt
          ? `${snap.current_node.description}\n\n【随机事件 · ${evt.title}】${evt.description}`
          : snap.current_node.description
        feed.value.push({
          id: `init-${Date.now()}`,
          role: 'dm',
          text: introText,
          timestamp: nowTime(),
        })
      }
    } catch (err) {
      connectionError.value =
        err instanceof Error
          ? err.message
          : '无法连接后端服务（请确认 uvicorn 已启动在 8000 端口）'
    } finally {
      isLoading.value = false
    }
  }

  async function loadWorlds() {
    worlds.value = await fetchWorlds()
  }

  async function loadCharacters() {
    characters.value = await fetchCharacters()
  }

  async function loadLLMConfigs() {
    const data = await fetchLLMConfigs()
    llmConfigs.value = data.configs
  }

  // ---------- 人物卡 CRUD ----------

  async function saveCharacter(
    payload: { name: string; bio: string; allocation: Record<string, number> },
    profileId?: string,
  ) {
    if (profileId) {
      await updateCharacter(profileId, payload)
    } else {
      await createCharacter(payload)
    }
    await loadCharacters()
  }

  async function removeCharacter(profileId: string) {
    await deleteCharacter(profileId)
    await loadCharacters()
  }

  // ---------- 世界观 CRUD ----------

  async function saveWorld(rawTemplate: Record<string, unknown>, existingWorldId?: string) {
    if (existingWorldId) {
      await updateWorldTemplate(existingWorldId, rawTemplate)
    } else {
      await uploadWorldTemplate(rawTemplate)
    }
    await loadWorlds()
  }

  async function removeWorld(worldId: string) {
    await deleteWorldTemplate(worldId)
    await loadWorlds()
  }

  // ---------- LLM CRUD & 热切换 ----------

  async function saveLLM(
    payload: {
      name: string
      base_url: string
      model: string
      api_key?: string
      temperature: number
      is_active?: boolean
    },
    configId?: string,
  ) {
    if (configId) {
      await updateLLMConfig(configId, payload)
    } else {
      await createLLMConfig({
        name: payload.name,
        base_url: payload.base_url,
        model: payload.model,
        api_key: payload.api_key ?? '',
        temperature: payload.temperature,
        is_active: payload.is_active,
      })
    }
    await loadLLMConfigs()
  }

  async function switchLLM(configId: string) {
    await activateLLMConfig(configId)
    await loadLLMConfigs()
  }

  async function removeLLM(configId: string) {
    await deleteLLMConfig(configId)
    await loadLLMConfigs()
  }

  // ---------- 塔科夫物品栏 & 战利品 ----------

  function setDragging(
    payload: { source: 'loot' | 'inventory'; item: Item; rotated: boolean } | null,
  ) {
    draggingItem.value = payload
    if (payload) inventoryError.value = null
  }

  function toggleDraggingRotate() {
    if (draggingItem.value) {
      draggingItem.value = {
        ...draggingItem.value,
        rotated: !draggingItem.value.rotated,
      }
    }
  }

  async function dropItemToGrid(x: number, y: number) {
    const drag = draggingItem.value
    if (!drag) return
    inventoryError.value = null
    try {
      if (drag.source === 'loot') {
        snapshot.value = await placeLootItem({
          item_id: drag.item.item_id,
          x,
          y,
          rotated: drag.rotated,
        })
      } else {
        snapshot.value = await moveInventoryItem({
          item_id: drag.item.item_id,
          x,
          y,
          rotated: drag.rotated,
        })
      }
    } catch (err) {
      inventoryError.value = err instanceof Error ? err.message : '无法放置在此处'
    } finally {
      draggingItem.value = null
    }
  }

  async function rotatePlacedItem(itemId: string, x: number, y: number, currentRotated: boolean) {
    inventoryError.value = null
    try {
      snapshot.value = await moveInventoryItem({
        item_id: itemId,
        x,
        y,
        rotated: !currentRotated,
      })
    } catch (err) {
      inventoryError.value = err instanceof Error ? err.message : '旋转失败（空间不足）'
    }
  }

  async function deleteItem(itemId: string) {
    inventoryError.value = null
    try {
      snapshot.value = await deleteInventoryItem(itemId)
    } catch (err) {
      inventoryError.value = err instanceof Error ? err.message : '删除失败'
    }
  }

  async function discardLoot(itemId: string) {
    inventoryError.value = null
    snapshot.value = await discardLootItem(itemId)
  }

  async function clearLoot() {
    inventoryError.value = null
    snapshot.value = await clearPendingLoot()
  }

  async function learnSkill(skillId: string, replaceSkillId?: string | null) {
    inventoryError.value = null
    try {
      snapshot.value = await learnPendingSkill({
        skill_id: skillId,
        replace_skill_id: replaceSkillId ?? null,
      })
    } catch (err) {
      inventoryError.value = err instanceof Error ? err.message : '习得技能失败'
    }
  }

  async function discardSkill(skillId: string) {
    inventoryError.value = null
    snapshot.value = await discardPendingSkill(skillId)
  }

  // ---------- 冒险流转 ----------

  async function refreshSuggestions(recentNarrative = '') {
    isLoadingSuggestions.value = true
    try {
      suggestions.value = await fetchSuggestions(recentNarrative)
    } catch {
      suggestions.value = []
    } finally {
      isLoadingSuggestions.value = false
    }
  }

  async function startAdventureWithProfile(
    worldId: string,
    characterId: string,
    mapConfig?: MapGenConfig,
  ) {
    isLoading.value = true
    connectionError.value = null
    try {
      const res = await startNewGame({
        world_id: worldId,
        character_id: characterId,
        use_random_map: true,
        map_config: mapConfig,
      })
      snapshot.value = res.snapshot
      const meta = res.snapshot.world_meta
      const playerName = res.snapshot.player?.name ?? '冒险者'
      feed.value = [
        {
          id: `start-${Date.now()}`,
          role: 'system',
          text: `已载入《${meta?.title ?? worldId}》，角色：${playerName}。目标：${meta?.goal ?? ''}`,
          timestamp: nowTime(),
        },
      ]
      if (res.snapshot.current_node) {
        const evt = res.snapshot.current_node.active_event
        const introText = evt
          ? `${res.snapshot.current_node.description}\n\n【随机事件 · ${evt.title}】${evt.description}`
          : res.snapshot.current_node.description
        feed.value.push({
          id: `dm-start-${Date.now()}`,
          role: 'dm',
          text: introText,
          timestamp: nowTime(),
        })
      }
      activeView.value = 'play'
      void refreshSuggestions(res.snapshot.current_node?.description ?? '')
    } finally {
      isLoading.value = false
    }
  }

  function continueAdventure() {
    activeView.value = 'play'
    if (suggestions.value.length === 0) {
      const lastDm = [...feed.value].reverse().find((i) => i.role === 'dm')
      void refreshSuggestions(lastDm?.text ?? '')
    }
  }

  function backToHome() {
    if (isStreaming.value) return
    activeView.value = 'home'
  }

  async function resetWorld() {
    if (isStreaming.value) return
    isLoading.value = true
    connectionError.value = null
    try {
      const res = await resetGame()
      snapshot.value = res.snapshot
      feed.value = [
        {
          id: `reset-${Date.now()}`,
          role: 'system',
          text: `已重置当前剧本《${res.snapshot.world_meta?.title ?? ''}》。`,
          timestamp: nowTime(),
        },
      ]
      if (res.snapshot.current_node) {
        const evt = res.snapshot.current_node.active_event
        const introText = evt
          ? `${res.snapshot.current_node.description}\n\n【随机事件 · ${evt.title}】${evt.description}`
          : res.snapshot.current_node.description
        feed.value.push({
          id: `dm-reset-${Date.now()}`,
          role: 'dm',
          text: introText,
          timestamp: nowTime(),
        })
      }
      void refreshSuggestions(res.snapshot.current_node?.description ?? '')
    } catch (err) {
      connectionError.value = err instanceof Error ? err.message : '重置失败'
    } finally {
      isLoading.value = false
    }
  }

  async function sendAction(userInput: string) {
    const text = userInput.trim()
    if (!text || isStreaming.value) return

    connectionError.value = null
    isStreaming.value = true

    feed.value.push({
      id: `p-${Date.now()}`,
      role: 'player',
      text,
      timestamp: nowTime(),
    })

    const dmId = `dm-${Date.now() + 1}`
    feed.value.push({
      id: dmId,
      role: 'dm',
      text: '',
      rolls: [],
      stateChanges: [],
      streaming: true,
      timestamp: nowTime(),
    })

    const getDmItem = () => feed.value.find((item) => item.id === dmId)

    try {
      await streamAction(text, {
        onTurnResult(payload) {
          const item = getDmItem()
          if (!item) return
          item.rolls = payload.rolls ?? []
          item.stateChanges = payload.state_changes ?? []
          item.ragHits = payload.rag_hits ?? item.ragHits
          item.fallbackReason = payload.fallback_reason ?? item.fallbackReason
          if (payload.result && typeof payload.result.error === 'string') {
            item.ruleError = payload.result.error
          }
          lastTurnFx.value = {
            seq: Date.now(),
            rolls: payload.rolls ?? [],
            stateChanges: payload.state_changes ?? [],
            ruleError:
              payload.result && typeof payload.result.error === 'string'
                ? payload.result.error
                : undefined,
          }
        },
        onNarrativeDelta(delta) {
          const item = getDmItem()
          if (!item) return
          item.text += delta
        },
        onAgentTrace(trace) {
          const item = getDmItem()
          if (!item) return
          item.agentTrace = trace
          item.ragHits = trace.rag_hits ?? item.ragHits
          item.fallbackReason = trace.fallback_reason ?? item.fallbackReason
          item.pendingConfirmation = trace.pending_confirmation ?? null
        },
        onSnapshot(newSnap) {
          snapshot.value = newSnap
        },
        onSuggestions(list) {
          suggestions.value = list
        },
        onDone() {
          const item = getDmItem()
          if (item) item.streaming = false
          const isEnded =
            snapshot.value?.game_status === 'victory' ||
            snapshot.value?.game_status === 'defeat' ||
            snapshot.value?.player?.is_alive === false
          if (!isEnded) {
            void refreshSuggestions(item?.text ?? '')
          }
        },
        onError(message) {
          const item = getDmItem()
          if (item) {
            item.streaming = false
            item.ruleError = message
            if (!item.text) item.text = `服务返回异常：${message}`
          }
        },
      })
    } catch (err) {
      const msg = err instanceof Error ? err.message : '请求中断'
      connectionError.value = msg
      const item = getDmItem()
      if (item) {
        item.streaming = false
        item.ruleError = msg
        if (!item.text) item.text = '后端连接中断。'
      }
    } finally {
      const item = getDmItem()
      if (item) item.streaming = false
      isStreaming.value = false
    }
  }

  return {
    activeView,
    snapshot,
    worlds,
    characters,
    llmConfigs,
    activeLLM,
    feed,
    suggestions,
    isLoadingSuggestions,
    isStreaming,
    isLoading,
    connectionError,
    inventoryError,
    lastTurnFx,
    draggingItem,
    bootstrap,
    refreshSuggestions,
    loadWorlds,
    loadCharacters,
    loadLLMConfigs,
    saveCharacter,
    removeCharacter,
    saveWorld,
    removeWorld,
    saveLLM,
    switchLLM,
    removeLLM,
    setDragging,
    toggleDraggingRotate,
    dropItemToGrid,
    rotatePlacedItem,
    deleteItem,
    discardLoot,
    clearLoot,
    learnSkill,
    discardSkill,
    startAdventureWithProfile,
    continueAdventure,
    backToHome,
    resetWorld,
    sendAction,
  }
})
