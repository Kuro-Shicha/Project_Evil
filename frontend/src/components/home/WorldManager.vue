<script setup lang="ts">
import { Globe2, Pencil, Plus, Sliders, Trash2, Upload } from 'lucide-vue-next'
import { computed, ref } from 'vue'
import { fetchWorldDetail } from '../../api/client'
import { useGameStore } from '../../stores/gameStore'
import type { MapGenConfig } from '../../types/game'

const store = useGameStore()

const editingWorldId = ref<string | null>(null)
const formWorldId = ref('')
const formTitle = ref('')
const formGenre = ref('暗黑奇幻')
const formGoal = ref('')
const formBackgroundPrompt = ref('')

// 玩家可配置的地图生成参数（节点内容与敌人均由 LLM 根据世界观动态生成，前端不再填写 nodes/enemies）
const formNumLayers = ref(5)
const formMinNodes = ref(2)
const formMaxNodes = ref(3)
const formEnemyStrength = ref(1.0)
const formWeightTown = ref(15)
const formWeightEvent = ref(42)
const formWeightCombat = ref(43)

const fileInputRef = ref<HTMLInputElement | null>(null)
const errorMsg = ref<string | null>(null)
const statusMsg = ref<string | null>(null)
const saving = ref(false)

const totalWeight = computed(() =>
  Math.max(1, formWeightTown.value + formWeightEvent.value + formWeightCombat.value),
)

const strengthLabel = computed(() => {
  const v = formEnemyStrength.value
  if (v <= 0.75) return '轻松'
  if (v <= 1.1) return '标准'
  if (v <= 1.45) return '困难'
  return '噩梦'
})

function applyMapConfig(cfg?: MapGenConfig) {
  formNumLayers.value = cfg?.num_layers ?? 5
  formMinNodes.value = cfg?.min_nodes_per_layer ?? 2
  formMaxNodes.value = cfg?.max_nodes_per_layer ?? 3
  formEnemyStrength.value = cfg?.enemy_strength ?? 1.0
  formWeightTown.value = Math.round((cfg?.node_weights?.town ?? 0.15) * 100)
  formWeightEvent.value = Math.round((cfg?.node_weights?.event ?? 0.42) * 100)
  formWeightCombat.value = Math.round((cfg?.node_weights?.combat ?? 0.43) * 100)
}

function buildMapConfig(): MapGenConfig {
  const minN = Math.max(1, Math.min(4, Math.round(formMinNodes.value)))
  const maxN = Math.max(minN, Math.min(4, Math.round(formMaxNodes.value)))
  const sum = Math.max(1, formWeightTown.value + formWeightEvent.value + formWeightCombat.value)
  return {
    num_layers: Math.max(3, Math.min(8, Math.round(formNumLayers.value))),
    min_nodes_per_layer: minN,
    max_nodes_per_layer: maxN,
    enemy_strength: Number(Math.max(0.5, Math.min(2.0, formEnemyStrength.value)).toFixed(2)),
    node_weights: {
      town: Number((formWeightTown.value / sum).toFixed(3)),
      event: Number((formWeightEvent.value / sum).toFixed(3)),
      combat: Number((formWeightCombat.value / sum).toFixed(3)),
    },
  }
}

function fillNewTemplate() {
  editingWorldId.value = null
  formWorldId.value = `custom_world_${Date.now().toString().slice(-4)}`
  formTitle.value = '自定义世界观'
  formGenre.value = '暗黑奇幻'
  formGoal.value = '深入未知禁区，击败终局首领并揭开真相。'
  formBackgroundPrompt.value =
    '这是一个充满未知危机与古老遗迹的架空世界。请紧扣世界观生成各节点地名、环境描写与敌人，严格遵循确定性骰点结果叙事。'
  applyMapConfig()
  errorMsg.value = null
  statusMsg.value = null
}

fillNewTemplate()

async function startEdit(worldId: string) {
  errorMsg.value = null
  statusMsg.value = null
  try {
    const detail = await fetchWorldDetail(worldId)
    editingWorldId.value = detail.world_id
    formWorldId.value = detail.world_id
    formTitle.value = detail.title
    formGenre.value = detail.genre
    formGoal.value = detail.goal
    formBackgroundPrompt.value = detail.background_prompt
    applyMapConfig(detail.map_config)
  } catch (err) {
    errorMsg.value = err instanceof Error ? err.message : '加载剧本详情失败'
  }
}

async function handleSave() {
  errorMsg.value = null
  statusMsg.value = null
  saving.value = true
  try {
    const payload = {
      world_id: formWorldId.value.trim(),
      title: formTitle.value.trim(),
      genre: formGenre.value.trim(),
      goal: formGoal.value.trim(),
      background_prompt: formBackgroundPrompt.value.trim(),
      map_config: buildMapConfig(),
    }
    await store.saveWorld(payload, editingWorldId.value ?? undefined)
    statusMsg.value = editingWorldId.value
      ? `世界观《${payload.title}》已更新（地图节点与敌人将在开局与探索时由 LLM 动态生成）`
      : `新世界观《${payload.title}》已创建并热加载`
    editingWorldId.value = payload.world_id
  } catch (err) {
    errorMsg.value = err instanceof Error ? err.message : '保存失败，请检查输入参数'
  } finally {
    saving.value = false
  }
}

async function handleFileUpload(event: Event) {
  const input = event.target as HTMLInputElement
  const file = input.files?.[0]
  if (!file) return

  errorMsg.value = null
  statusMsg.value = null
  try {
    const raw = JSON.parse(await file.text())
    await store.saveWorld(raw)
    statusMsg.value = `已热加载外部世界观《${raw.title || raw.world_id}》`
  } catch (err) {
    errorMsg.value = err instanceof Error ? err.message : '导入失败'
  } finally {
    input.value = ''
  }
}

async function handleDelete(worldId: string, title: string) {
  errorMsg.value = null
  statusMsg.value = null
  try {
    await store.removeWorld(worldId)
    if (editingWorldId.value === worldId) fillNewTemplate()
    statusMsg.value = `已删除世界观《${title}》`
  } catch (err) {
    errorMsg.value = err instanceof Error ? err.message : '删除失败'
  }
}
</script>

<template>
  <div class="grid gap-5 lg:grid-cols-[0.95fr_1.35fr]">
    <!-- 左栏：世界观卷宗库 -->
    <div class="crpg-panel space-y-3.5 p-5">
      <div class="flex flex-wrap items-center justify-between gap-2 border-b border-[#e0ceb1]/12 pb-3">
        <h3 class="font-serif-rpg text-base font-bold text-[#f0e5d1]">
          世界观剧本库 ({{ store.worlds.length }})
        </h3>
        <div class="flex items-center gap-1.5">
          <input
            ref="fileInputRef"
            type="file"
            accept=".json"
            class="hidden"
            @change="handleFileUpload"
          />
          <button
            type="button"
            class="crpg-btn-ghost inline-flex items-center gap-1.5 px-2.5 py-1.5 text-xs"
            @click="fileInputRef?.click()"
          >
            <Upload class="h-3.5 w-3.5 text-[#c59f60]" />
            导入 JSON
          </button>
          <button
            type="button"
            class="crpg-btn-ghost inline-flex items-center gap-1.5 px-2.5 py-1.5 text-xs"
            @click="fillNewTemplate"
          >
            <Plus class="h-3.5 w-3.5 text-[#c59f60]" />
            新建
          </button>
        </div>
      </div>

      <div class="space-y-2.5">
        <div
          v-for="w in store.worlds"
          :key="w.world_id"
          class="border p-3.5 transition"
          :class="
            editingWorldId === w.world_id
              ? 'border-[#c59f60]/75 bg-[#221b12]'
              : 'border-[#e0ceb1]/10 bg-[#110f0d] hover:border-[#e0ceb1]/22'
          "
        >
          <div class="flex items-start justify-between gap-2">
            <div>
              <div class="flex flex-wrap items-center gap-2">
                <Globe2 class="h-4 w-4 text-[#c59f60]" />
                <span class="font-serif-rpg text-sm font-bold text-[#f2e7d3]">{{ w.title }}</span>
                <span
                  class="border border-[#c59f60]/35 bg-[#241c12] px-1.5 py-0.5 text-[10px] text-[#e5c78e]"
                >
                  {{ w.genre }}
                </span>
              </div>
              <p class="mt-1.5 text-xs leading-relaxed text-[#9a8f80]">{{ w.goal }}</p>
              <div class="font-mono-rpg mt-2 text-[11px] text-[#7c7265]">
                ID: {{ w.world_id }} ·
                {{ w.map_config?.num_layers ?? 5 }} 层 ·
                每层 {{ w.map_config?.min_nodes_per_layer ?? 2 }}~{{ w.map_config?.max_nodes_per_layer ?? 3 }} 节点 ·
                强度 {{ w.map_config?.enemy_strength ?? 1.0 }}x
              </div>
            </div>

            <div class="flex shrink-0 items-center gap-1">
              <button
                type="button"
                title="编辑世界观"
                class="crpg-btn-ghost p-1.5"
                @click="startEdit(w.world_id)"
              >
                <Pencil class="h-3.5 w-3.5" />
              </button>
              <button
                type="button"
                title="删除世界观"
                class="crpg-btn-ghost p-1.5 hover:border-[#c2414b]/60 hover:text-[#f3b6bc]"
                @click="handleDelete(w.world_id, w.title)"
              >
                <Trash2 class="h-3.5 w-3.5" />
              </button>
            </div>
          </div>
        </div>
      </div>
    </div>

    <!-- 右栏：世界观与地图生成参数编辑器（不手工配置节点/敌人 JSON，全部由 LLM 动态生成） -->
    <div class="crpg-panel space-y-4 p-5">
      <div class="flex flex-wrap items-center justify-between gap-2 border-b border-[#e0ceb1]/12 pb-3">
        <h3 class="font-serif-rpg text-base font-bold text-[#f0e5d1]">
          {{ editingWorldId ? `编辑世界观 · ${editingWorldId}` : '新建世界观设定' }}
        </h3>
        <span class="text-[11px] text-[#7c7265]">节点与敌人将在冒险时由 LLM 按世界观动态生成</span>
      </div>

      <div class="grid gap-3 sm:grid-cols-3">
        <label class="space-y-1">
          <span class="text-xs text-[#9a8f80]">世界观 ID *</span>
          <input
            v-model="formWorldId"
            :disabled="Boolean(editingWorldId)"
            type="text"
            class="crpg-input font-mono-rpg w-full px-3 py-1.5 text-xs disabled:opacity-50"
          />
        </label>
        <label class="space-y-1">
          <span class="text-xs text-[#9a8f80]">标题 *</span>
          <input
            v-model="formTitle"
            type="text"
            class="crpg-input w-full px-3 py-1.5 text-xs"
          />
        </label>
        <label class="space-y-1">
          <span class="text-xs text-[#9a8f80]">题材风格 *</span>
          <input
            v-model="formGenre"
            type="text"
            class="crpg-input w-full px-3 py-1.5 text-xs"
          />
        </label>
      </div>

      <label class="block space-y-1">
        <span class="text-xs text-[#9a8f80]">本局游戏目标 *</span>
        <input
          v-model="formGoal"
          type="text"
          class="crpg-input w-full px-3 py-1.5 text-xs"
        />
      </label>

      <label class="block space-y-1">
        <span class="text-xs text-[#9a8f80]">DM 世界观背景提示词（决定 LLM 生成节点、敌人与叙事的风格）</span>
        <textarea
          v-model="formBackgroundPrompt"
          rows="3"
          class="crpg-input w-full px-3 py-2 text-xs leading-relaxed"
        />
      </label>

      <!-- 默认地图生成参数区 -->
      <div class="crpg-inset space-y-3.5 p-4">
        <div class="flex items-center gap-2 border-b border-[#e0ceb1]/10 pb-2">
          <Sliders class="h-3.5 w-3.5 text-[#c59f60]" />
          <span class="font-serif-rpg text-xs font-bold text-[#ebcd91]">
            默认地图生成参数（开局时也可二次微调）
          </span>
        </div>

        <div class="grid gap-3 sm:grid-cols-3">
          <label class="space-y-1">
            <div class="flex justify-between text-[11px] text-[#9a8f80]">
              <span>地图总层数</span>
              <strong class="font-mono-rpg text-[#ebcd91]">{{ formNumLayers }} 层</strong>
            </div>
            <input
              v-model.number="formNumLayers"
              type="range"
              min="3"
              max="8"
              step="1"
              class="w-full accent-[#c8a05a]"
            />
          </label>

          <label class="space-y-1">
            <div class="flex justify-between text-[11px] text-[#9a8f80]">
              <span>每层最少节点数</span>
              <strong class="font-mono-rpg text-[#ebcd91]">{{ formMinNodes }} 个</strong>
            </div>
            <input
              v-model.number="formMinNodes"
              type="range"
              min="1"
              max="4"
              step="1"
              class="w-full accent-[#c8a05a]"
              @input="formMaxNodes = Math.max(formMaxNodes, formMinNodes)"
            />
          </label>

          <label class="space-y-1">
            <div class="flex justify-between text-[11px] text-[#9a8f80]">
              <span>每层最多节点数</span>
              <strong class="font-mono-rpg text-[#ebcd91]">{{ formMaxNodes }} 个</strong>
            </div>
            <input
              v-model.number="formMaxNodes"
              type="range"
              :min="formMinNodes"
              max="4"
              step="1"
              class="w-full accent-[#c8a05a]"
            />
          </label>
        </div>

        <label class="block space-y-1">
          <div class="flex justify-between text-[11px] text-[#9a8f80]">
            <span>敌人强度倍率（缩放敌人属性、血量与节点难度）</span>
            <strong class="font-mono-rpg text-[#f3a8ae]">
              {{ formEnemyStrength.toFixed(1) }}x · {{ strengthLabel }}
            </strong>
          </div>
          <input
            v-model.number="formEnemyStrength"
            type="range"
            min="0.5"
            max="2.0"
            step="0.1"
            class="w-full accent-[#cf535d]"
          />
        </label>

        <div class="grid gap-3 sm:grid-cols-3">
          <label class="space-y-1">
            <div class="flex justify-between text-[11px] text-[#98d8b7]">
              <span>城镇/休整权重</span>
              <strong class="font-mono-rpg">
                {{ Math.round((formWeightTown / totalWeight) * 100) }}%
              </strong>
            </div>
            <input
              v-model.number="formWeightTown"
              type="range"
              min="0"
              max="100"
              step="5"
              class="w-full accent-[#5aa882]"
            />
          </label>

          <label class="space-y-1">
            <div class="flex justify-between text-[11px] text-[#e7ca94]">
              <span>奇遇/事件权重</span>
              <strong class="font-mono-rpg">
                {{ Math.round((formWeightEvent / totalWeight) * 100) }}%
              </strong>
            </div>
            <input
              v-model.number="formWeightEvent"
              type="range"
              min="0"
              max="100"
              step="5"
              class="w-full accent-[#c59f60]"
            />
          </label>

          <label class="space-y-1">
            <div class="flex justify-between text-[11px] text-[#f3a8ae]">
              <span>战斗节点权重</span>
              <strong class="font-mono-rpg">
                {{ Math.round((formWeightCombat / totalWeight) * 100) }}%
              </strong>
            </div>
            <input
              v-model.number="formWeightCombat"
              type="range"
              min="0"
              max="100"
              step="5"
              class="w-full accent-[#cf535d]"
            />
          </label>
        </div>
      </div>

      <div
        v-if="errorMsg"
        class="border border-[#c2414b]/50 bg-[#261215] px-3 py-2 text-xs text-[#f3b6bc]"
      >
        {{ errorMsg }}
      </div>
      <div
        v-if="statusMsg"
        class="border border-[#4e8f6d]/50 bg-[#14241c] px-3 py-2 text-xs text-[#a3dec0]"
      >
        {{ statusMsg }}
      </div>

      <div class="flex justify-end gap-2 border-t border-[#e0ceb1]/12 pt-3">
        <button
          type="button"
          :disabled="saving"
          class="crpg-btn-brass px-6 py-2 text-xs disabled:opacity-40"
          @click="handleSave"
        >
          {{ saving ? '保存中...' : editingWorldId ? '保存世界观修改' : '创建并热加载世界观' }}
        </button>
      </div>
    </div>
  </div>
</template>
