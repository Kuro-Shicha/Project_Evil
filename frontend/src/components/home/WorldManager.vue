<script setup lang="ts">
import { BookOpen, Globe2, Pencil, Plus, Trash2, Upload } from 'lucide-vue-next'
import { computed, ref } from 'vue'
import {
  deleteWorldLore,
  fetchWorldDetail,
  fetchWorldLore,
  upsertWorldLore,
  type LoreChunkItem,
} from '../../api/client'
import { useGameStore } from '../../stores/gameStore'
import type { MapGenConfig } from '../../types/game'
import { createDefaultMapConfig } from '../../utils/gameFormat'
import MapConfigEditor from './MapConfigEditor.vue'

const store = useGameStore()

const activeRightTab = ref<'basic' | 'lore'>('basic')
const editingWorldId = ref<string | null>(null)
const formWorldId = ref('')
const formTitle = ref('')
const formGenre = ref('暗黑奇幻')
const formGoal = ref('')
const formBackgroundPrompt = ref('')
const formMapConfig = ref<MapGenConfig>(createDefaultMapConfig())

// 世界书（Lorebook）状态
const loreChunks = ref<LoreChunkItem[]>([])
const loreLoading = ref(false)
const loreSaving = ref(false)
const loreDocName = ref('')
const loreVisibility = ref<'public' | 'gm_only'>('public')
const loreContent = ref('')
const loreFileInputRef = ref<HTMLInputElement | null>(null)

const groupedLoreDocs = computed(() => {
  const map = new Map<
    string,
    {
      doc_name: string
      visibility: 'public' | 'gm_only'
      embedding_model: string
      chunks: LoreChunkItem[]
    }
  >()
  for (const ch of loreChunks.value) {
    const existing = map.get(ch.doc_name)
    if (existing) {
      existing.chunks.push(ch)
    } else {
      map.set(ch.doc_name, {
        doc_name: ch.doc_name,
        visibility: ch.visibility,
        embedding_model: ch.embedding_model,
        chunks: [ch],
      })
    }
  }
  return Array.from(map.values())
})

const fileInputRef = ref<HTMLInputElement | null>(null)
const errorMsg = ref<string | null>(null)
const statusMsg = ref<string | null>(null)
const saving = ref(false)

function applyMapConfig(cfg?: MapGenConfig) {
  formMapConfig.value = createDefaultMapConfig(cfg)
}

function fillNewTemplate() {
  editingWorldId.value = null
  activeRightTab.value = 'basic'
  loreChunks.value = []
  loreDocName.value = ''
  loreContent.value = ''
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

async function loadLoreChunks(worldId: string) {
  loreLoading.value = true
  try {
    const res = await fetchWorldLore(worldId)
    loreChunks.value = res.chunks
  } catch (err) {
    errorMsg.value = err instanceof Error ? err.message : '加载世界书失败'
  } finally {
    loreLoading.value = false
  }
}

async function startEdit(worldId: string, openTab: 'basic' | 'lore' = 'basic') {
  errorMsg.value = null
  statusMsg.value = null
  activeRightTab.value = openTab
  try {
    const detail = await fetchWorldDetail(worldId)
    editingWorldId.value = detail.world_id
    formWorldId.value = detail.world_id
    formTitle.value = detail.title
    formGenre.value = detail.genre
    formGoal.value = detail.goal
    formBackgroundPrompt.value = detail.background_prompt
    applyMapConfig(detail.map_config)
    await loadLoreChunks(detail.world_id)
  } catch (err) {
    errorMsg.value = err instanceof Error ? err.message : '加载剧本详情失败'
  }
}

async function handleLoreFileUpload(event: Event) {
  const input = event.target as HTMLInputElement
  const file = input.files?.[0]
  if (!file) return
  try {
    loreDocName.value = file.name
    loreContent.value = await file.text()
  } catch (err) {
    errorMsg.value = err instanceof Error ? err.message : '读取世界书文件失败'
  } finally {
    input.value = ''
  }
}

async function handleSaveLore() {
  if (!editingWorldId.value) return
  if (!loreDocName.value.trim() || !loreContent.value.trim()) {
    errorMsg.value = '请填写世界书文档名和正文内容'
    return
  }
  errorMsg.value = null
  statusMsg.value = null
  loreSaving.value = true
  try {
    const res = await upsertWorldLore(editingWorldId.value, {
      doc_name: loreDocName.value.trim(),
      content: loreContent.value,
      visibility: loreVisibility.value,
    })
    await loadLoreChunks(editingWorldId.value)
    statusMsg.value = `已入库《${res.doc_name}》（${res.chunk_count} 个切片，模式：${res.embedding_model}）`
    loreDocName.value = ''
    loreContent.value = ''
  } catch (err) {
    errorMsg.value = err instanceof Error ? err.message : '保存世界书失败'
  } finally {
    loreSaving.value = false
  }
}

async function handleDeleteLoreDoc(docName: string) {
  if (!editingWorldId.value) return
  errorMsg.value = null
  statusMsg.value = null
  try {
    await deleteWorldLore(editingWorldId.value, docName)
    await loadLoreChunks(editingWorldId.value)
    statusMsg.value = `已删除世界书《${docName}》`
  } catch (err) {
    errorMsg.value = err instanceof Error ? err.message : '删除世界书失败'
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
      map_config: formMapConfig.value,
    }
    await store.saveWorld(payload, editingWorldId.value ?? undefined)
    statusMsg.value = editingWorldId.value
      ? `剧本《${payload.title}》已更新`
      : `剧本《${payload.title}》已创建`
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
  <div class="grid gap-8 lg:grid-cols-[0.95fr_1.35fr] lg:divide-x-2 lg:divide-[#1a1c2c]/20">
    <!-- 左栏：剧本列表 -->
    <div class="space-y-3">
      <div class="flex flex-wrap items-center justify-between gap-2 border-b-2 border-[#1a1c2c] pb-3">
        <h3 class="font-serif-rpg text-base font-bold text-[#1a1c2c]">
          剧本库 ({{ store.worlds.length }})
        </h3>
        <div class="flex items-center gap-2">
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
            <Upload class="h-3.5 w-3.5" />
            导入 JSON
          </button>
          <button
            type="button"
            class="crpg-btn-ghost inline-flex items-center gap-1.5 px-2.5 py-1.5 text-xs"
            @click="fillNewTemplate"
          >
            <Plus class="h-3.5 w-3.5" />
            新建
          </button>
        </div>
      </div>

      <div class="divide-y-2 divide-[#1a1c2c]/20">
        <div
          v-for="w in store.worlds"
          :key="w.world_id"
          class="border-l-4 py-3.5 pl-3.5 pr-1"
          :class="
            editingWorldId === w.world_id
              ? 'border-l-[#ff004d] bg-white'
              : 'border-l-transparent hover:bg-[#ffec27]/40'
          "
        >
          <div class="flex items-start justify-between gap-2">
            <div>
              <div class="flex flex-wrap items-center gap-2">
                <Globe2 class="h-4 w-4 text-[#ff004d]" />
                <span class="font-serif-rpg text-sm font-bold text-[#1a1c2c]">{{ w.title }}</span>
                <span class="text-[11px] text-[#1a1c2c]/60">{{ w.genre }}</span>
              </div>
              <p class="mt-1.5 text-xs leading-relaxed text-[#1a1c2c]/60">{{ w.goal }}</p>
              <div class="font-mono-rpg mt-2 text-[11px] text-[#1a1c2c]/45">
                {{ w.world_id }} ·
                {{ w.map_config?.num_layers ?? 9 }} 层 ·
                每层 {{ w.map_config?.min_nodes_per_layer ?? 2 }}~{{ w.map_config?.max_nodes_per_layer ?? 4 }} 节点 ·
                强度 {{ w.map_config?.enemy_strength ?? 1.0 }}x
              </div>
            </div>

            <div class="flex shrink-0 items-center gap-2">
              <button
                type="button"
                title="世界书 (RAG)"
                class="border-2 border-[#1a1c2c] bg-white p-1.5 text-[#1a1c2c] shadow-[2px_2px_0_#1a1c2c] hover:bg-[#ffec27] active:translate-x-[2px] active:translate-y-[2px] active:shadow-none"
                @click="startEdit(w.world_id, 'lore')"
              >
                <BookOpen class="h-3.5 w-3.5" />
              </button>
              <button
                type="button"
                title="编辑"
                class="border-2 border-[#1a1c2c] bg-white p-1.5 text-[#1a1c2c] shadow-[2px_2px_0_#1a1c2c] hover:bg-[#29adff] hover:text-white active:translate-x-[2px] active:translate-y-[2px] active:shadow-none"
                @click="startEdit(w.world_id, 'basic')"
              >
                <Pencil class="h-3.5 w-3.5" />
              </button>
              <button
                type="button"
                title="删除"
                class="border-2 border-[#1a1c2c] bg-white p-1.5 text-[#1a1c2c] shadow-[2px_2px_0_#1a1c2c] hover:bg-[#ff004d] hover:text-white active:translate-x-[2px] active:translate-y-[2px] active:shadow-none"
                @click="handleDelete(w.world_id, w.title)"
              >
                <Trash2 class="h-3.5 w-3.5" />
              </button>
            </div>
          </div>
        </div>
      </div>
    </div>

    <!-- 右栏：剧本编辑器 / 世界书 -->
    <div class="space-y-4 lg:pl-8">
      <div class="flex flex-wrap items-center justify-between gap-2 border-b-2 border-[#1a1c2c] pb-3">
        <h3 class="font-serif-rpg text-base font-bold text-[#1a1c2c]">
          {{ editingWorldId ? `编辑剧本 · ${editingWorldId}` : '新建剧本' }}
        </h3>
        <div v-if="editingWorldId" class="flex items-center gap-1.5">
          <button
            type="button"
            class="border-2 border-[#1a1c2c] px-2.5 py-1 text-xs font-bold"
            :class="
              activeRightTab === 'basic'
                ? 'bg-[#1a1c2c] text-white'
                : 'bg-white text-[#1a1c2c] hover:bg-[#ffec27]/50'
            "
            @click="activeRightTab = 'basic'"
          >
            基础设定与地图
          </button>
          <button
            type="button"
            class="inline-flex items-center gap-1 border-2 border-[#1a1c2c] px-2.5 py-1 text-xs font-bold"
            :class="
              activeRightTab === 'lore'
                ? 'bg-[#1a1c2c] text-white'
                : 'bg-white text-[#1a1c2c] hover:bg-[#ffec27]/50'
            "
            @click="activeRightTab = 'lore'"
          >
            <BookOpen class="h-3.5 w-3.5" />
            世界书 ({{ loreChunks.length }})
          </button>
        </div>
      </div>

      <template v-if="activeRightTab === 'basic' || !editingWorldId">
        <div class="grid gap-3 sm:grid-cols-3">
          <label class="space-y-1">
            <span class="text-xs text-[#1a1c2c]/60">剧本 ID *</span>
            <input
              v-model="formWorldId"
              :disabled="Boolean(editingWorldId)"
              type="text"
              class="crpg-input font-mono-rpg w-full px-3 py-1.5 text-xs disabled:opacity-50"
            />
          </label>
          <label class="space-y-1">
            <span class="text-xs text-[#1a1c2c]/60">标题 *</span>
            <input
              v-model="formTitle"
              type="text"
              class="crpg-input w-full px-3 py-1.5 text-xs"
            />
          </label>
          <label class="space-y-1">
            <span class="text-xs text-[#1a1c2c]/60">题材风格 *</span>
            <input
              v-model="formGenre"
              type="text"
              class="crpg-input w-full px-3 py-1.5 text-xs"
            />
          </label>
        </div>

        <label class="block space-y-1">
          <span class="text-xs text-[#1a1c2c]/60">通关目标 *</span>
          <input
            v-model="formGoal"
            type="text"
            class="crpg-input w-full px-3 py-1.5 text-xs"
          />
        </label>

        <label class="block space-y-1">
          <span class="text-xs text-[#1a1c2c]/60">世界观背景设定</span>
          <textarea
            v-model="formBackgroundPrompt"
            rows="3"
            class="crpg-input w-full px-3 py-2 text-xs leading-relaxed"
          />
        </label>

        <!-- 默认地图参数 -->
        <MapConfigEditor
          v-model="formMapConfig"
          title="默认地图参数"
          :compact="true"
        />

        <div
          v-if="errorMsg"
          class="border-4 border-[#ff004d] bg-white px-3 py-2 text-xs font-bold text-[#ff004d]"
        >
          {{ errorMsg }}
        </div>
        <div
          v-if="statusMsg"
          class="border-4 border-[#00e436] bg-white px-3 py-2 text-xs font-bold text-[#1a1c2c]"
        >
          {{ statusMsg }}
        </div>

        <div class="flex justify-end gap-3 border-t-2 border-[#1a1c2c] pt-3">
          <button
            type="button"
            :disabled="saving"
            class="crpg-btn-brass px-6 py-2 text-xs disabled:opacity-40"
            @click="handleSave"
          >
            {{ saving ? '保存中...' : editingWorldId ? '保存修改' : '创建剧本' }}
          </button>
        </div>
      </template>

      <!-- 世界书 (RAG Lorebook) 管理面板 -->
      <template v-else>
        <div class="space-y-3 border-2 border-[#1a1c2c] bg-white p-3">
          <div class="flex flex-wrap items-center justify-between gap-2">
            <span class="text-xs font-bold text-[#1a1c2c]">导入 / 更新 Markdown 世界书</span>
            <div>
              <input
                ref="loreFileInputRef"
                type="file"
                accept=".md,.txt"
                class="hidden"
                @change="handleLoreFileUpload"
              />
              <button
                type="button"
                class="crpg-btn-ghost inline-flex items-center gap-1 px-2 py-1 text-[11px]"
                @click="loreFileInputRef?.click()"
              >
                <Upload class="h-3 w-3" />
                选择 .md / .txt
              </button>
            </div>
          </div>

          <div class="grid gap-2 sm:grid-cols-2">
            <input
              v-model="loreDocName"
              type="text"
              placeholder="文档名称，例如：边陲编年史.md"
              class="crpg-input px-2.5 py-1.5 text-xs"
            />
            <select
              v-model="loreVisibility"
              class="crpg-input px-2.5 py-1.5 text-xs"
            >
              <option value="public">玩家可见（public · 对话与生成均可用）</option>
              <option value="gm_only">仅 GM 暗线（gm_only · 仅节点渲染可见，防剧透）</option>
            </select>
          </div>

          <textarea
            v-model="loreContent"
            rows="5"
            placeholder="支持使用 # 标题 分节，系统将自动切片并执行本地向量化入库..."
            class="crpg-input w-full px-3 py-2 text-xs leading-relaxed"
          />

          <div class="flex justify-end">
            <button
              type="button"
              :disabled="loreSaving"
              class="crpg-btn-brass px-4 py-1.5 text-xs disabled:opacity-40"
              @click="handleSaveLore"
            >
              {{ loreSaving ? '向量化入库中...' : '切片并入库' }}
            </button>
          </div>
        </div>

        <div
          v-if="errorMsg"
          class="border-4 border-[#ff004d] bg-white px-3 py-2 text-xs font-bold text-[#ff004d]"
        >
          {{ errorMsg }}
        </div>
        <div
          v-if="statusMsg"
          class="border-4 border-[#00e436] bg-white px-3 py-2 text-xs font-bold text-[#1a1c2c]"
        >
          {{ statusMsg }}
        </div>

        <div class="space-y-2">
          <div class="text-xs font-bold text-[#1a1c2c]/70">
            已入库文档 ({{ groupedLoreDocs.length }})
          </div>
          <div v-if="loreLoading" class="py-4 text-center text-xs text-[#1a1c2c]/50">
            正在读取世界书切片...
          </div>
          <div
            v-else-if="groupedLoreDocs.length === 0"
            class="border-2 border-dashed border-[#1a1c2c]/30 p-4 text-center text-xs text-[#1a1c2c]/50"
          >
            当前剧本暂无世界书文档，可在上方导入或新建。
          </div>
          <div
            v-for="doc in groupedLoreDocs"
            :key="doc.doc_name"
            class="border-2 border-[#1a1c2c] bg-white p-3"
          >
            <div class="flex items-center justify-between gap-2">
              <div class="flex flex-wrap items-center gap-2">
                <span class="font-serif-rpg text-xs font-bold text-[#1a1c2c]">{{ doc.doc_name }}</span>
                <span
                  class="px-1.5 py-0.5 text-[10px] font-bold"
                  :class="
                    doc.visibility === 'gm_only'
                      ? 'bg-[#ff004d] text-white'
                      : 'bg-[#29adff] text-white'
                  "
                >
                  {{ doc.visibility === 'gm_only' ? 'GM 暗线' : '玩家可见' }}
                </span>
                <span class="font-mono-rpg text-[10px] text-[#1a1c2c]/55">
                  {{ doc.chunks.length }} 切片 · {{ doc.embedding_model || 'bm25_only' }}
                </span>
              </div>
              <button
                type="button"
                title="删除文档"
                class="border-2 border-[#1a1c2c] bg-white p-1 text-[#1a1c2c] hover:bg-[#ff004d] hover:text-white"
                @click="handleDeleteLoreDoc(doc.doc_name)"
              >
                <Trash2 class="h-3.5 w-3.5" />
              </button>
            </div>
            <div class="mt-2 space-y-1.5 border-t border-[#1a1c2c]/15 pt-2">
              <div
                v-for="ch in doc.chunks"
                :key="ch.chunk_id"
                class="bg-[#f4f4f0] px-2 py-1.5 text-[11px] leading-relaxed text-[#1a1c2c]/80"
              >
                <span class="font-bold text-[#1a1c2c]">[{{ ch.title }}]</span>
                {{ ch.content }}
              </div>
            </div>
          </div>
        </div>
      </template>
    </div>
  </div>
</template>
