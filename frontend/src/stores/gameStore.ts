import { defineStore } from 'pinia'
import { computed, ref, watch } from 'vue'
import {
  activateLLMConfig,
  buyShopOffer,
  clearPendingLoot,
  combatAttack,
  combatCastSkill,
  combatDefend,
  combatUseItem,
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
  fetchWorldsWithDiagnostics,
  learnPendingSkill,
  leaveShop,
  moveInventoryItem,
  moveToNode as apiMoveToNode,
  patchWorldTemplate,
  pickSkillReward,
  pickTreasure,
  placeLootItem,
  resetGame,
  sortInventory,
  startNewGame,
  streamAction,
  submitEventChoice,
  submitScenarioChoice,
  submitTownAction,
  updateCharacter,
  updateLLMConfig,
  uploadWorldTemplate,
  useInventoryItem,
} from '../api/client'
import type {
  CharacterProfile,
  CombatActionResponse,
  CombatTurnEntry,
  FeedItem,
  GameSnapshot,
  Item,
  LLMConfigItem,
  MapGenConfig,
  TurnResultPayload,
  WorldDiagnostic,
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
  const worldDiagnostics = ref<WorldDiagnostic[]>([])
  const characters = ref<CharacterProfile[]>([])
  const llmConfigs = ref<LLMConfigItem[]>([])

  const feed = ref<FeedItem[]>([])
  const suggestions = ref<string[]>([])
  const isLoadingSuggestions = ref(false)
  const isStreaming = ref(false)
  const isLoading = ref(false)
  const connectionError = ref<string | null>(null)
  const inventoryError = ref<string | null>(null)

  // 独立战斗界面状态
  const combatViewOpen = ref(false)
  const isCombatActing = ref(false)
  const combatError = ref<string | null>(null)
  const combatTurnLogs = ref<CombatTurnEntry[]>([])
  const lastCombatNodeId = ref<string | null>(null)

  const isVictory = computed(() => snapshot.value?.game_status === 'victory')
  const isDefeat = computed(
    () =>
      snapshot.value?.game_status === 'defeat' || snapshot.value?.player?.is_alive === false,
  )
  const isGameEnded = computed(() => isVictory.value || isDefeat.value)
  const pendingScenarioEvent = computed(
    () => snapshot.value?.scenario?.pending_event ?? null,
  )
  const scenarioQuests = computed(() => snapshot.value?.scenario?.quests ?? [])
  const scenarioEnding = computed(
    () => snapshot.value?.scenario?.final_ending ?? null,
  )

  const isCombatActive = computed(() => {
    const snap = snapshot.value
    const node = snap?.current_node
    if (!snap || !node || isGameEnded.value) return false
    const aliveEnemies = (snap.node_enemies ?? []).some((e) => e.is_alive)
    return node.active_event?.event_type === 'combat' && !node.event_resolved && aliveEnemies
  })

  function resetCombatState() {
    combatTurnLogs.value = []
    combatError.value = null
    lastCombatNodeId.value = null
    combatViewOpen.value = isCombatActive.value
  }

  function buildIntroFeedItem(
    node: NonNullable<GameSnapshot['current_node']>,
    idPrefix: string,
  ): FeedItem {
    const evt = node.active_event
    const introText = evt
      ? `${node.description}\n\n【随机事件 · ${evt.title}】${evt.description}`
      : node.description
    return {
      id: `${idPrefix}-${Date.now()}`,
      role: 'dm',
      text: introText,
      timestamp: nowTime(),
    }
  }

  watch(
    [isCombatActive, () => snapshot.value?.current_node?.node_id ?? null],
    ([active, nodeId], prev) => {
      const prevActive = prev?.[0] ?? false
      const prevNodeId = prev?.[1] ?? null
      if (!active) return
      const isNewCombatNode = Boolean(nodeId && nodeId !== lastCombatNodeId.value)
      const enteredCombat = !prevActive || nodeId !== prevNodeId
      if (isNewCombatNode) {
        combatTurnLogs.value = []
        combatError.value = null
        lastCombatNodeId.value = nodeId
        combatViewOpen.value = true
      } else if (enteredCombat) {
        combatError.value = null
        combatViewOpen.value = true
      }
    },
    { immediate: true },
  )

  function openCombatView() {
    combatError.value = null
    combatViewOpen.value = true
  }

  function closeCombatView() {
    combatViewOpen.value = false
  }

  function _recordCombatAction(actionLabel: string, resp: CombatActionResponse) {
    snapshot.value = resp.snapshot
    const summary = resp.combat_log?.text || actionLabel
    if (resp.combat_log) {
      feed.value.push(resp.combat_log)
    }
    combatTurnLogs.value.push({
      id: `ct-${Date.now()}-${combatTurnLogs.value.length}`,
      round: combatTurnLogs.value.length + 1,
      playerInput: actionLabel,
      narrative: '',
      streaming: false,
      summary,
      rolls: resp.rolls ?? [],
      stateChanges: resp.state_changes ?? [],
      result: resp.result ?? {},
      timestamp: resp.combat_log?.timestamp ?? nowTime(),
    })
    lastTurnFx.value = {
      seq: Date.now(),
      stateChanges: resp.state_changes ?? [],
    }
    if (resp.result?.combat_ended || resp.result?.victory) {
      void refreshSuggestions(summary)
    }
  }

  async function sendCombatAction(userInput: string) {
    const text = userInput.trim()
    if (!text || isStreaming.value || isCombatActing.value) return

    connectionError.value = null
    combatError.value = null
    isStreaming.value = true

    const turnId = `ct-${Date.now()}-${combatTurnLogs.value.length}`
    combatTurnLogs.value.push({
      id: turnId,
      round: combatTurnLogs.value.length + 1,
      playerInput: text,
      narrative: '',
      streaming: true,
      summary: '',
      rolls: [],
      stateChanges: [],
      result: {},
      timestamp: nowTime(),
    })

    const getTurn = () => combatTurnLogs.value.find((t) => t.id === turnId)

    const expectedRunId = snapshot.value?.run_id ?? snapshot.value?.world_meta?.run_id ?? null

    try {
      await streamAction(
        text,
        {
          onTurnResult(payload) {
            if (
              expectedRunId &&
              (snapshot.value?.run_id ?? snapshot.value?.world_meta?.run_id ?? null) !== expectedRunId
            ) {
              return
            }
            const turn = getTurn()
            if (!turn) return
            turn.rolls = payload.rolls ?? []
            turn.stateChanges = payload.state_changes ?? []
            turn.result = payload.result ?? {}
            turn.fallbackReason = payload.fallback_reason ?? null
            if (payload.result && typeof payload.result.error === 'string') {
              turn.ruleError = payload.result.error
            }
            lastTurnFx.value = {
              seq: Date.now(),
              stateChanges: payload.state_changes ?? [],
            }
          },
          onNarrativeDelta(delta) {
            const turn = getTurn()
            if (!turn) return
            turn.narrative += delta
          },
          onCombatLog(entry) {
            const turn = getTurn()
            if (turn) {
              turn.summary = entry.text
            }
            feed.value.push(entry)
          },
          onSnapshot(newSnap) {
            snapshot.value = newSnap
          },
          onDone() {
            const turn = getTurn()
            if (turn) turn.streaming = false
            if (!isGameEnded.value && !isCombatActive.value) {
              void refreshSuggestions(turn?.narrative || turn?.summary || '')
            }
          },
          onError(message) {
            const turn = getTurn()
            combatError.value = message
            if (turn) {
              turn.streaming = false
              turn.ruleError = message
              if (!turn.narrative) turn.narrative = `处理异常：${message}`
            }
          },
        },
        { compactLog: true },
      )
    } catch (err) {
      const msg = err instanceof Error ? err.message : '请求中断'
      connectionError.value = msg
      combatError.value = msg
      const turn = getTurn()
      if (turn) {
        turn.streaming = false
        turn.ruleError = msg
      }
    } finally {
      const turn = getTurn()
      if (turn) turn.streaming = false
      isStreaming.value = false
    }
  }

  async function performCombatAttack(
    targetId: string,
    attrName: 'strength' | 'dexterity' | 'intelligence',
  ) {
    if (isCombatActing.value || isStreaming.value) return
    isCombatActing.value = true
    combatError.value = null
    try {
      const labelMap = {
        strength: '力量攻击',
        dexterity: '敏捷攻击',
        intelligence: '智力法术',
      }
      const resp = await combatAttack({ target_id: targetId, attr_name: attrName })
      _recordCombatAction(labelMap[attrName], resp)
    } catch (err) {
      combatError.value = err instanceof Error ? err.message : '攻击失败'
    } finally {
      isCombatActing.value = false
    }
  }

  async function performCombatSkill(skillId: string, targetId?: string | null) {
    if (isCombatActing.value || isStreaming.value) return
    isCombatActing.value = true
    combatError.value = null
    try {
      const skill = snapshot.value?.player?.skills?.find(
        (s) => s.skill_id === skillId || s.name === skillId,
      )
      const resp = await combatCastSkill({ skill_id: skillId, target_id: targetId ?? null })
      _recordCombatAction(`技能·${skill?.name ?? skillId}`, resp)
    } catch (err) {
      combatError.value = err instanceof Error ? err.message : '释放技能失败'
    } finally {
      isCombatActing.value = false
    }
  }

  async function chooseScenarioOption(eventId: string, choiceId: string) {
    if (isStreaming.value || isCombatActing.value || !snapshot.value) return
    const runId = snapshot.value.run_id ?? snapshot.value.world_meta?.run_id ?? ''
    const expectedVersion = snapshot.value.world.version
    isCombatActing.value = true
    connectionError.value = null
    try {
      const resp = await submitScenarioChoice({
        run_id: runId,
        expected_version: expectedVersion,
        event_id: eventId,
        choice_id: choiceId,
      })
      snapshot.value = resp.snapshot
      if (resp.scenario_log) {
        feed.value.push(resp.scenario_log)
      }
      lastTurnFx.value = {
        seq: Date.now(),
        stateChanges: resp.state_changes ?? [],
      }
    } catch (err) {
      connectionError.value = err instanceof Error ? err.message : '提交剧情选择失败'
    } finally {
      isCombatActing.value = false
    }
  }

  async function chooseEventOption(choiceId: string) {
    if (isStreaming.value || isCombatActing.value) return
    isCombatActing.value = true
    connectionError.value = null
    try {
      const resp = await submitEventChoice(choiceId)
      snapshot.value = resp.snapshot
      if (resp.event_log) {
        feed.value.push(resp.event_log)
      }
      lastTurnFx.value = {
        seq: Date.now(),
        stateChanges: resp.state_changes ?? [],
      }
      void refreshSuggestions(resp.event_log?.text ?? '')
    } catch (err) {
      connectionError.value = err instanceof Error ? err.message : '执行事件方案失败'
    } finally {
      isCombatActing.value = false
    }
  }

  async function performCombatDefend() {
    if (isCombatActing.value || isStreaming.value) return
    isCombatActing.value = true
    combatError.value = null
    try {
      const resp = await combatDefend()
      _recordCombatAction('防守架势', resp)
    } catch (err) {
      combatError.value = err instanceof Error ? err.message : '防守架势失败'
    } finally {
      isCombatActing.value = false
    }
  }

  async function buyShopItem(offerId: string) {
    if (isStreaming.value || isCombatActing.value) return
    isCombatActing.value = true
    connectionError.value = null
    try {
      const resp = await buyShopOffer(offerId)
      snapshot.value = resp.snapshot
      if (resp.shop_log) feed.value.push(resp.shop_log)
      lastTurnFx.value = { seq: Date.now(), stateChanges: resp.state_changes ?? [] }
    } catch (err) {
      connectionError.value = err instanceof Error ? err.message : '购买失败'
    } finally {
      isCombatActing.value = false
    }
  }

  async function leaveShopNode() {
    if (isStreaming.value || isCombatActing.value) return
    isCombatActing.value = true
    connectionError.value = null
    try {
      const resp = await leaveShop()
      snapshot.value = resp.snapshot
      if (resp.shop_log) feed.value.push(resp.shop_log)
    } catch (err) {
      connectionError.value = err instanceof Error ? err.message : '离开行商失败'
    } finally {
      isCombatActing.value = false
    }
  }

  async function pickTreasureItem(itemId?: string | null) {
    if (isStreaming.value || isCombatActing.value) return
    isCombatActing.value = true
    connectionError.value = null
    try {
      const resp = await pickTreasure(itemId ?? null)
      snapshot.value = resp.snapshot
      if (resp.treasure_log) feed.value.push(resp.treasure_log)
      lastTurnFx.value = { seq: Date.now(), stateChanges: resp.state_changes ?? [] }
    } catch (err) {
      connectionError.value = err instanceof Error ? err.message : '开启宝箱失败'
    } finally {
      isCombatActing.value = false
    }
  }

  async function chooseSkillReward(skillId?: string | null, replaceSkillId?: string | null) {
    if (isStreaming.value || isCombatActing.value) return
    isCombatActing.value = true
    connectionError.value = null
    try {
      const resp = await pickSkillReward({
        skill_id: skillId ?? null,
        replace_skill_id: replaceSkillId ?? null,
      })
      snapshot.value = resp.snapshot
      feed.value.push({
        id: `sk-rew-${Date.now()}`,
        role: 'system',
        text: resp.summary,
        timestamp: nowTime(),
      })
    } catch (err) {
      connectionError.value = err instanceof Error ? err.message : '选择技能奖励失败'
    } finally {
      isCombatActing.value = false
    }
  }

  async function runTownAction(
    actionType: 'camp_rest' | 'resupply' | 'calm_mind' | 'upgrade_skill' | 'leave_town',
    skillId?: string | null,
  ) {
    if (isStreaming.value || isCombatActing.value) return
    isCombatActing.value = true
    connectionError.value = null
    try {
      const resp = await submitTownAction(actionType, skillId ?? null)
      snapshot.value = resp.snapshot
      if (resp.town_log) {
        feed.value.push(resp.town_log)
      }
      lastTurnFx.value = {
        seq: Date.now(),
        stateChanges: resp.state_changes ?? [],
      }
      if (resp.snapshot.current_node?.event_resolved) {
        void refreshSuggestions(resp.town_log?.text ?? '')
      }
    } catch (err) {
      connectionError.value = err instanceof Error ? err.message : '执行城镇整备失败'
    } finally {
      isCombatActing.value = false
    }
  }

  async function performCombatUseItem(itemId: string) {
    if (isCombatActing.value || isStreaming.value) return
    isCombatActing.value = true
    combatError.value = null
    try {
      const placed = snapshot.value?.player?.inventory?.items?.find(
        (p) => p.item.item_id === itemId,
      )
      const resp = await combatUseItem(itemId)
      _recordCombatAction(`道具·${placed?.item.name ?? itemId}`, resp)
    } catch (err) {
      combatError.value = err instanceof Error ? err.message : '使用道具失败'
    } finally {
      isCombatActing.value = false
    }
  }

  // 供 Phaser 3 游戏舞台监听的实时视觉特效信号
  const lastTurnFx = ref<{
    seq: number
    stateChanges: TurnResultPayload['state_changes']
  } | null>(null)

  // 共享拖拽状态：基于 Pointer Events 支持从战利品/背包跨网格拖拽 + 拖拽中按 R 键四向 90° 旋转
  const draggingItem = ref<{
    source: 'loot' | 'inventory'
    item: Item
    rotated: boolean
    rotation: number
    pointerX: number
    pointerY: number
    cellSize: number
  } | null>(null)

  const activeLLM = computed(
    () => llmConfigs.value.find((c) => c.is_active) ?? null,
  )

  async function bootstrap() {
    isLoading.value = true
    connectionError.value = null
    try {
      const [snap, history, worldRes, charList, llmData] = await Promise.all([
        fetchSnapshot().catch(() => null as GameSnapshot | null),
        fetchHistory().catch(() => [] as FeedItem[]),
        fetchWorldsWithDiagnostics(),
        fetchCharacters(),
        fetchLLMConfigs(),
      ])
      snapshot.value = snap
      worlds.value = worldRes.worlds
      worldDiagnostics.value = worldRes.diagnostics
      characters.value = charList
      llmConfigs.value = llmData.configs

      if (history.length > 0) {
        feed.value = history
      } else if (feed.value.length === 0 && snap?.current_node) {
        feed.value.push(buildIntroFeedItem(snap.current_node, 'init'))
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
    const res = await fetchWorldsWithDiagnostics()
    worlds.value = res.worlds
    worldDiagnostics.value = res.diagnostics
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

  async function saveWorld(
    rawTemplate: Record<string, unknown>,
    existingWorldId?: string,
    options?: { replace?: boolean },
  ) {
    if (existingWorldId) {
      await patchWorldTemplate(existingWorldId, rawTemplate)
    } else {
      await uploadWorldTemplate(rawTemplate, options)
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
    payload: {
      source: 'loot' | 'inventory'
      item: Item
      rotated?: boolean
      rotation?: number
      pointerX?: number
      pointerY?: number
      cellSize?: number
    } | null,
  ) {
    if (!payload) {
      draggingItem.value = null
      return
    }
    const rot =
      typeof payload.rotation === 'number'
        ? ((payload.rotation % 4) + 4) % 4
        : payload.rotated
          ? 1
          : 0
    draggingItem.value = {
      source: payload.source,
      item: payload.item,
      rotation: rot,
      rotated: rot % 2 === 1,
      pointerX: payload.pointerX ?? 0,
      pointerY: payload.pointerY ?? 0,
      cellSize: payload.cellSize ?? 44,
    }
    inventoryError.value = null
  }

  function updateDraggingPointer(pointerX: number, pointerY: number) {
    if (draggingItem.value) {
      draggingItem.value = {
        ...draggingItem.value,
        pointerX,
        pointerY,
      }
    }
  }

  function toggleDraggingRotate() {
    if (draggingItem.value) {
      const nextRot = (draggingItem.value.rotation + 1) % 4
      draggingItem.value = {
        ...draggingItem.value,
        rotation: nextRot,
        rotated: nextRot % 2 === 1,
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
          rotation: drag.rotation,
        })
      } else {
        snapshot.value = await moveInventoryItem({
          item_id: drag.item.item_id,
          x,
          y,
          rotated: drag.rotated,
          rotation: drag.rotation,
        })
      }
    } catch (err) {
      inventoryError.value = err instanceof Error ? err.message : '无法放置在此处'
    } finally {
      draggingItem.value = null
    }
  }

  async function rotatePlacedItem(
    itemId: string,
    x: number,
    y: number,
    currentRotation: number | boolean,
  ) {
    inventoryError.value = null
    const curRot =
      typeof currentRotation === 'number' ? currentRotation : currentRotation ? 1 : 0
    const nextRot = (curRot + 1) % 4
    try {
      snapshot.value = await moveInventoryItem({
        item_id: itemId,
        x,
        y,
        rotated: nextRot % 2 === 1,
        rotation: nextRot,
      })
    } catch (err) {
      inventoryError.value = err instanceof Error ? err.message : '旋转失败（空间不足）'
    }
  }

  async function sortInventoryGrid() {
    inventoryError.value = null
    try {
      snapshot.value = await sortInventory()
    } catch (err) {
      inventoryError.value = err instanceof Error ? err.message : '整理失败'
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

  async function moveToNode(targetNodeId: string) {
    if (isStreaming.value || isCombatActing.value || isGameEnded.value) return
    isCombatActing.value = true
    connectionError.value = null
    try {
      const resp = await apiMoveToNode(targetNodeId)
      snapshot.value = resp.snapshot
      if (resp.move_log) {
        feed.value.push(resp.move_log)
      }
      lastTurnFx.value = {
        seq: Date.now(),
        stateChanges: resp.state_changes ?? [],
      }
      if (!isCombatActive.value && !isGameEnded.value) {
        void refreshSuggestions(resp.move_log?.text ?? '')
      }
    } catch (err) {
      connectionError.value = err instanceof Error ? err.message : '移动节点失败'
    } finally {
      isCombatActing.value = false
    }
  }

  async function useItem(itemId: string) {
    if (isStreaming.value || isCombatActing.value) return
    inventoryError.value = null
    isCombatActing.value = true
    try {
      if (isCombatActive.value) {
        const placed = snapshot.value?.player?.inventory?.items?.find(
          (p) => p.item.item_id === itemId,
        )
        const resp = await combatUseItem(itemId)
        _recordCombatAction(`道具·${placed?.item.name ?? itemId}`, resp)
      } else {
        snapshot.value = await useInventoryItem(itemId)
      }
    } catch (err) {
      inventoryError.value = err instanceof Error ? err.message : '使用失败'
    } finally {
      isCombatActing.value = false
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
      resetCombatState()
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
        feed.value.push(buildIntroFeedItem(res.snapshot.current_node, 'dm-start'))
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
    if (isStreaming.value || isCombatActing.value) return
    if (!isCombatActive.value) {
      combatViewOpen.value = false
    }
    activeView.value = 'home'
  }

  async function resetWorld() {
    if (isStreaming.value || isCombatActing.value) return
    isLoading.value = true
    connectionError.value = null
    try {
      const res = await resetGame()
      snapshot.value = res.snapshot
      resetCombatState()
      feed.value = [
        {
          id: `reset-${Date.now()}`,
          role: 'system',
          text: `已重置当前剧本《${res.snapshot.world_meta?.title ?? ''}》。`,
          timestamp: nowTime(),
        },
      ]
      if (res.snapshot.current_node) {
        feed.value.push(buildIntroFeedItem(res.snapshot.current_node, 'dm-reset'))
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
    if (!text || isStreaming.value || isCombatActing.value) return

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
            stateChanges: payload.state_changes ?? [],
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
        onDone() {
          const item = getDmItem()
          if (item) item.streaming = false
          if (!isGameEnded.value) {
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
    worldDiagnostics,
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
    combatViewOpen,
    isVictory,
    isDefeat,
    isGameEnded,
    pendingScenarioEvent,
    scenarioQuests,
    scenarioEnding,
    isCombatActive,
    isCombatActing,
    combatError,
    combatTurnLogs,
    lastTurnFx,
    draggingItem,
    openCombatView,
    closeCombatView,
    sendCombatAction,
    performCombatAttack,
    performCombatSkill,
    performCombatDefend,
    performCombatUseItem,
    chooseScenarioOption,
    chooseEventOption,
    runTownAction,
    buyShopItem,
    leaveShopNode,
    pickTreasureItem,
    chooseSkillReward,
    moveToNode,
    bootstrap,
    refreshSuggestions,
    saveCharacter,
    removeCharacter,
    saveWorld,
    removeWorld,
    saveLLM,
    switchLLM,
    removeLLM,
    setDragging,
    updateDraggingPointer,
    toggleDraggingRotate,
    dropItemToGrid,
    rotatePlacedItem,
    sortInventoryGrid,
    deleteItem,
    useItem,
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
