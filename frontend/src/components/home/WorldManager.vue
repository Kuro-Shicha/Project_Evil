<script setup lang="ts">
import { Globe2, Pencil, Plus, Trash2, Upload } from 'lucide-vue-next'
import { ref } from 'vue'
import { fetchWorldDetail } from '../../api/client'
import { useGameStore } from '../../stores/gameStore'

const store = useGameStore()

const editingWorldId = ref<string | null>(null)
const formWorldId = ref('')
const formTitle = ref('')
const formGenre = ref('暗黑奇幻')
const formGoal = ref('')
const formBackgroundPrompt = ref('')
const formStartNodeId = ref('node_1')
const formNodesJson = ref('')
const formEnemiesJson = ref('')

const fileInputRef = ref<HTMLInputElement | null>(null)
const errorMsg = ref<string | null>(null)
const statusMsg = ref<string | null>(null)
const saving = ref(false)

function fillNewTemplate() {
  editingWorldId.value = null
  formWorldId.value = `custom_world_${Date.now().toString().slice(-4)}`
  formTitle.value = '自定义冒险剧本'
  formGenre.value = '暗黑奇幻'
  formGoal.value = '探索未知遗迹并击败深处守卫。'
  formBackgroundPrompt.value = '请扮演一位沉浸感极强的地下城主，严格遵循确定性骰点结果进行叙事。'
  formStartNodeId.value = 'n1'
  formNodesJson.value = JSON.stringify(
    [
      {
        node_id: 'n1',
        node_name: '边境营地',
        node_type: 'town',
        description: '安全的补给营地，可休整或前往遗迹入口。',
        difficulty: 0,
        neighbor_nodes: ['n2'],
        enemy_ids: [],
        visited: true,
      },
      {
        node_id: 'n2',
        node_name: '遗迹深处',
        node_type: 'combat',
        description: '古老的石像守卫挡住了宝箱！',
        difficulty: 10,
        neighbor_nodes: ['n1'],
        enemy_ids: ['e1'],
        visited: false,
      },
    ],
    null,
    2,
  )
  formEnemiesJson.value = JSON.stringify(
    [
      {
        entity_id: 'e1',
        name: '石像守卫',
        is_player: false,
        attributes: {
          strength: 50,
          dexterity: 35,
          intelligence: 25,
          fortune: 30,
          will: 50,
          tolerance: 55,
        },
        hp: 80,
        max_hp: 80,
        mp: 20,
        max_mp: 20,
        is_alive: true,
        extra_dice: [4, 6],
        status_effects: [],
      },
    ],
    null,
    2,
  )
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
    formStartNodeId.value = detail.start_node_id
    formNodesJson.value = JSON.stringify(detail.nodes, null, 2)
    formEnemiesJson.value = JSON.stringify(detail.enemies, null, 2)
  } catch (err) {
    errorMsg.value = err instanceof Error ? err.message : '加载剧本详情失败'
  }
}

async function handleSave() {
  errorMsg.value = null
  statusMsg.value = null
  saving.value = true
  try {
    const nodes = JSON.parse(formNodesJson.value)
    const enemies = JSON.parse(formEnemiesJson.value || '[]')
    const payload = {
      world_id: formWorldId.value.trim(),
      title: formTitle.value.trim(),
      genre: formGenre.value.trim(),
      goal: formGoal.value.trim(),
      background_prompt: formBackgroundPrompt.value.trim(),
      start_node_id: formStartNodeId.value.trim(),
      nodes,
      enemies,
    }
    await store.saveWorld(payload, editingWorldId.value ?? undefined)
    statusMsg.value = editingWorldId.value
      ? `剧本《${payload.title}》已更新并通过连通性校验`
      : `新剧本《${payload.title}》已创建并热加载`
    editingWorldId.value = payload.world_id
  } catch (err) {
    errorMsg.value = err instanceof Error ? err.message : '保存失败（请检查 JSON 格式与节点连通性）'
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
    statusMsg.value = `已热加载外部剧本《${raw.title || raw.world_id}》`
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
    statusMsg.value = `已删除剧本《${title}》`
  } catch (err) {
    errorMsg.value = err instanceof Error ? err.message : '删除失败'
  }
}
</script>

<template>
  <div class="grid gap-4 lg:grid-cols-[0.95fr_1.35fr]">
    <!-- 左侧：世界观剧本列表 -->
    <div class="space-y-3 rounded-2xl border border-stone-800 bg-stone-950/80 p-4">
      <div class="flex flex-wrap items-center justify-between gap-2">
        <h3 class="font-serif-rpg text-base font-bold text-amber-100">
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
            class="inline-flex items-center gap-1 rounded-lg border border-stone-700 bg-stone-900 px-2.5 py-1 text-xs text-stone-300 hover:border-amber-500/50 hover:text-amber-200"
            @click="fileInputRef?.click()"
          >
            <Upload class="h-3.5 w-3.5" />
            导入 JSON
          </button>
          <button
            type="button"
            class="inline-flex items-center gap-1 rounded-lg border border-amber-500/40 bg-amber-500/15 px-2.5 py-1 text-xs text-amber-200 hover:bg-amber-500/25"
            @click="fillNewTemplate"
          >
            <Plus class="h-3.5 w-3.5" />
            新建
          </button>
        </div>
      </div>

      <div class="space-y-2.5">
        <div
          v-for="w in store.worlds"
          :key="w.world_id"
          class="rounded-xl border p-3 transition"
          :class="
            editingWorldId === w.world_id
              ? 'border-amber-500/70 bg-amber-500/10'
              : 'border-stone-800 bg-stone-900/60 hover:border-stone-700'
          "
        >
          <div class="flex items-start justify-between gap-2">
            <div>
              <div class="flex items-center gap-2">
                <Globe2 class="h-4 w-4 text-amber-400" />
                <span class="font-serif-rpg text-sm font-bold text-stone-100">{{ w.title }}</span>
                <span class="rounded bg-stone-800 px-1.5 py-0.5 text-[10px] text-amber-300">
                  {{ w.genre }}
                </span>
              </div>
              <p class="mt-1 text-xs text-stone-400">{{ w.goal }}</p>
              <div class="mt-1.5 font-mono text-[11px] text-stone-500">
                ID: {{ w.world_id }} · {{ w.node_count }} 节点 · {{ w.enemy_count }} 敌人
              </div>
            </div>

            <div class="flex items-center gap-1">
              <button
                type="button"
                title="编辑剧本"
                class="rounded-lg border border-stone-700 p-1.5 text-stone-300 hover:border-amber-500/50 hover:text-amber-200"
                @click="startEdit(w.world_id)"
              >
                <Pencil class="h-3.5 w-3.5" />
              </button>
              <button
                type="button"
                title="删除剧本"
                class="rounded-lg border border-stone-700 p-1.5 text-stone-400 hover:border-rose-500/50 hover:text-rose-300"
                @click="handleDelete(w.world_id, w.title)"
              >
                <Trash2 class="h-3.5 w-3.5" />
              </button>
            </div>
          </div>
        </div>
      </div>
    </div>

    <!-- 右侧：可视化 + JSON 剧本编辑器 -->
    <div class="space-y-3 rounded-2xl border border-stone-800 bg-stone-950/80 p-4">
      <div class="flex items-center justify-between border-b border-stone-800 pb-2.5">
        <h3 class="font-serif-rpg text-base font-bold text-stone-100">
          {{ editingWorldId ? `编辑剧本 · ${editingWorldId}` : '新建世界观剧本插件' }}
        </h3>
        <span class="text-[11px] text-stone-500">保存时自动校验 Schema 与 BFS 连通性</span>
      </div>

      <div class="grid gap-3 sm:grid-cols-3">
        <label class="space-y-1">
          <span class="text-xs text-stone-400">剧本 ID *</span>
          <input
            v-model="formWorldId"
            :disabled="Boolean(editingWorldId)"
            type="text"
            class="w-full rounded-xl border border-stone-700 bg-stone-900 px-3 py-1.5 font-mono text-xs text-stone-100 outline-none focus:border-amber-500 disabled:opacity-50"
          />
        </label>
        <label class="space-y-1">
          <span class="text-xs text-stone-400">剧本标题 *</span>
          <input
            v-model="formTitle"
            type="text"
            class="w-full rounded-xl border border-stone-700 bg-stone-900 px-3 py-1.5 text-xs text-stone-100 outline-none focus:border-amber-500"
          />
        </label>
        <label class="space-y-1">
          <span class="text-xs text-stone-400">题材风格 *</span>
          <input
            v-model="formGenre"
            type="text"
            class="w-full rounded-xl border border-stone-700 bg-stone-900 px-3 py-1.5 text-xs text-stone-100 outline-none focus:border-amber-500"
          />
        </label>
      </div>

      <div class="grid gap-3 sm:grid-cols-[1fr_140px]">
        <label class="space-y-1">
          <span class="text-xs text-stone-400">本局游戏目标 *</span>
          <input
            v-model="formGoal"
            type="text"
            class="w-full rounded-xl border border-stone-700 bg-stone-900 px-3 py-1.5 text-xs text-stone-100 outline-none focus:border-amber-500"
          />
        </label>
        <label class="space-y-1">
          <span class="text-xs text-stone-400">起点节点 ID *</span>
          <input
            v-model="formStartNodeId"
            type="text"
            class="w-full rounded-xl border border-stone-700 bg-stone-900 px-3 py-1.5 font-mono text-xs text-stone-100 outline-none focus:border-amber-500"
          />
        </label>
      </div>

      <label class="block space-y-1">
        <span class="text-xs text-stone-400">DM 世界观背景提示词（决定 AI 的叙事风格与世界规则）</span>
        <textarea
          v-model="formBackgroundPrompt"
          rows="2"
          class="w-full rounded-xl border border-stone-700 bg-stone-900 px-3 py-2 text-xs text-stone-100 outline-none focus:border-amber-500"
        />
      </label>

      <div class="grid gap-3 sm:grid-cols-2">
        <label class="block space-y-1">
          <span class="text-xs text-stone-400">地图节点定义 (nodes JSON)</span>
          <textarea
            v-model="formNodesJson"
            rows="9"
            class="w-full rounded-xl border border-stone-700 bg-[#0b0a0d] p-2.5 font-mono text-[11px] text-stone-200 outline-none focus:border-amber-500"
          />
        </label>
        <label class="block space-y-1">
          <span class="text-xs text-stone-400">敌人定义 (enemies JSON)</span>
          <textarea
            v-model="formEnemiesJson"
            rows="9"
            class="w-full rounded-xl border border-stone-700 bg-[#0b0a0d] p-2.5 font-mono text-[11px] text-stone-200 outline-none focus:border-amber-500"
          />
        </label>
      </div>

      <div
        v-if="errorMsg"
        class="rounded-xl border border-rose-500/40 bg-rose-500/15 px-3 py-2 text-xs text-rose-200"
      >
        {{ errorMsg }}
      </div>
      <div
        v-if="statusMsg"
        class="rounded-xl border border-emerald-500/40 bg-emerald-500/15 px-3 py-2 text-xs text-emerald-200"
      >
        {{ statusMsg }}
      </div>

      <div class="flex justify-end gap-2">
        <button
          type="button"
          :disabled="saving"
          class="rounded-xl bg-gradient-to-r from-amber-600 to-amber-500 px-5 py-2 text-xs font-bold text-stone-950 hover:from-amber-500 hover:to-amber-400 disabled:opacity-40"
          @click="handleSave"
        >
          {{ saving ? '校验并保存中...' : editingWorldId ? '保存剧本修改' : '创建并热加载剧本' }}
        </button>
      </div>
    </div>
  </div>
</template>
