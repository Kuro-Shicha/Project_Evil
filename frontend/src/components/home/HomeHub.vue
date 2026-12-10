<script setup lang="ts">
import {
  Compass,
  Cpu,
  FileText,
  Globe2,
  Play,
  Sparkles,
  Swords,
  Users,
} from 'lucide-vue-next'
import { computed, ref, watchEffect } from 'vue'
import { useGameStore } from '../../stores/gameStore'
import CharacterManager from './CharacterManager.vue'
import LLMManager from './LLMManager.vue'
import PromptManager from './PromptManager.vue'
import WorldManager from './WorldManager.vue'

type HomeTab = 'start' | 'characters' | 'worlds' | 'prompt' | 'llm'

const store = useGameStore()
const activeTab = ref<HomeTab>('start')

const selectedCharacterId = ref('')
const selectedWorldId = ref('')
const startError = ref<string | null>(null)

watchEffect(() => {
  if (!selectedCharacterId.value && store.characters.length > 0) {
    selectedCharacterId.value = store.characters[0].profile_id
  }
  if (!selectedWorldId.value && store.worlds.length > 0) {
    selectedWorldId.value = store.worlds[0].world_id
  }
})

const hasActiveSave = computed(() => Boolean(store.snapshot?.current_node))

const tabs: Array<{ id: HomeTab; label: string; icon: unknown }> = [
  { id: 'start', label: '开始游戏', icon: Compass },
  { id: 'characters', label: '人物卡', icon: Users },
  { id: 'worlds', label: '世界观剧本', icon: Globe2 },
  { id: 'prompt', label: '叙事提示词', icon: FileText },
  { id: 'llm', label: '模型配置', icon: Cpu },
]

async function handleStartNew() {
  startError.value = null
  if (!selectedCharacterId.value) {
    startError.value = '请先在「人物卡管理」中创建并选择一张人物卡'
    return
  }
  if (!selectedWorldId.value) {
    startError.value = '请先在「世界观剧本」中准备至少一个剧本'
    return
  }
  try {
    await store.startAdventureWithProfile(selectedWorldId.value, selectedCharacterId.value)
  } catch (err) {
    startError.value = err instanceof Error ? err.message : '开启新局失败'
  }
}
</script>

<template>
  <div class="mx-auto flex min-h-screen max-w-[1320px] flex-col gap-5 p-4 md:p-6">
    <!-- 顶部主标题栏 -->
    <header
      class="flex flex-wrap items-center justify-between gap-4 rounded-2xl border border-stone-800/90 bg-stone-950/85 px-5 py-4 backdrop-blur-md"
    >
      <div class="flex items-center gap-3">
        <div
          class="flex h-11 w-11 items-center justify-center rounded-xl border border-amber-500/50 bg-amber-500/15 text-amber-300 shadow-[0_0_24px_-6px_rgba(245,158,11,0.5)]"
        >
          <Swords class="h-6 w-6" />
        </div>
        <div>
          <h1 class="font-serif-rpg text-xl font-bold tracking-wider text-amber-100">
            PROJECT EVIL
          </h1>
        </div>
      </div>

      <div class="flex flex-wrap items-center gap-2.5">
        <!-- 当前生效 LLM 状态指示 -->
        <button
          type="button"
          class="inline-flex items-center gap-1.5 rounded-xl border px-3 py-1.5 text-xs transition"
          :class="
            store.activeLLM
              ? 'border-emerald-500/40 bg-emerald-500/10 text-emerald-200 hover:bg-emerald-500/20'
              : 'border-rose-500/40 bg-rose-500/10 text-rose-200 hover:bg-rose-500/20'
          "
          @click="activeTab = 'llm'"
        >
          <Cpu class="h-3.5 w-3.5" />
          <span v-if="store.activeLLM">
            LLM: <strong>{{ store.activeLLM.name }}</strong> ({{ store.activeLLM.model }})
          </span>
          <span v-else>未配置 LLM（点击配置）</span>
        </button>

        <!-- 继续当前存档 -->
        <button
          v-if="hasActiveSave"
          type="button"
          class="inline-flex items-center gap-1.5 rounded-xl border border-amber-500/50 bg-amber-500/15 px-4 py-1.5 text-xs font-semibold text-amber-200 transition hover:bg-amber-500/25"
          @click="store.continueAdventure()"
        >
          <Play class="h-3.5 w-3.5" />
          继续当前对局 (v{{ store.snapshot?.world.version }})
        </button>
      </div>
    </header>

    <!-- 4 大功能导航 Tab -->
    <nav class="flex flex-wrap gap-2">
      <button
        v-for="tab in tabs"
        :key="tab.id"
        type="button"
        class="inline-flex items-center gap-2 rounded-xl border px-4 py-2 text-sm font-medium transition"
        :class="
          activeTab === tab.id
            ? 'border-amber-500/70 bg-amber-500/20 text-amber-100 shadow-[0_0_20px_-8px_rgba(245,158,11,0.6)]'
            : 'border-stone-800 bg-stone-950/70 text-stone-400 hover:border-stone-700 hover:text-stone-200'
        "
        @click="activeTab = tab.id"
      >
        <component :is="tab.icon" class="h-4 w-4" />
        {{ tab.label }}
      </button>
    </nav>

    <!-- Tab 1: 冒险启程（选人物卡 + 选世界观剧本开局） -->
    <section
      v-if="activeTab === 'start'"
      class="space-y-5 rounded-2xl border border-stone-800/90 bg-stone-950/80 p-5 backdrop-blur-md"
    >
      <div class="grid gap-5 lg:grid-cols-2">
        <!-- 选择人物卡 -->
        <div class="space-y-3">
          <div class="flex items-center justify-between">
            <h2 class="font-serif-rpg text-base font-bold text-stone-100">
              1. 选择人物卡
            </h2>
            <button
              type="button"
              class="text-xs text-amber-300 hover:underline"
              @click="activeTab = 'characters'"
            >
              管理 / 新建人物卡 →
            </button>
          </div>
          <div class="grid gap-2.5">
            <button
              v-for="ch in store.characters"
              :key="ch.profile_id"
              type="button"
              class="rounded-xl border p-3.5 text-left transition"
              :class="
                selectedCharacterId === ch.profile_id
                  ? 'border-amber-500/80 bg-amber-500/15'
                  : 'border-stone-800 bg-stone-900/60 hover:border-stone-700'
              "
              @click="selectedCharacterId = ch.profile_id"
            >
              <div class="flex items-center justify-between">
                <span class="font-serif-rpg text-sm font-bold text-stone-100">{{ ch.name }}</span>
                <span class="font-mono text-xs text-stone-400">
                  HP {{ ch.max_hp }} · MP {{ ch.max_mp }}
                </span>
              </div>
              <p v-if="ch.bio" class="mt-1 text-xs text-stone-400">{{ ch.bio }}</p>
              <div class="mt-2 flex flex-wrap gap-2 font-mono text-[11px] text-amber-200/90">
                <span>力{{ ch.attributes.strength }}</span>
                <span>敏{{ ch.attributes.dexterity }}</span>
                <span>智{{ ch.attributes.intelligence }}</span>
                <span>运{{ ch.attributes.fortune }}</span>
                <span>意{{ ch.attributes.will }}</span>
                <span>耐{{ ch.attributes.tolerance }}</span>
              </div>
            </button>
          </div>
        </div>

        <!-- 选择世界观剧本 -->
        <div class="space-y-3">
          <div class="flex items-center justify-between">
            <h2 class="font-serif-rpg text-base font-bold text-stone-100">
              2. 选择世界观剧本
            </h2>
            <button
              type="button"
              class="text-xs text-amber-300 hover:underline"
              @click="activeTab = 'worlds'"
            >
              编辑 / 导入剧本 →
            </button>
          </div>
          <div class="grid gap-2.5">
            <button
              v-for="w in store.worlds"
              :key="w.world_id"
              type="button"
              class="rounded-xl border p-3.5 text-left transition"
              :class="
                selectedWorldId === w.world_id
                  ? 'border-amber-500/80 bg-amber-500/15'
                  : 'border-stone-800 bg-stone-900/60 hover:border-stone-700'
              "
              @click="selectedWorldId = w.world_id"
            >
              <div class="flex items-center justify-between">
                <span class="font-serif-rpg text-sm font-bold text-stone-100">{{ w.title }}</span>
                <span class="rounded bg-stone-800 px-2 py-0.5 text-[10px] text-amber-300">
                  {{ w.genre }}
                </span>
              </div>
              <p class="mt-1 text-xs text-stone-400">{{ w.goal }}</p>
              <div class="mt-2 font-mono text-[11px] text-stone-500">
                {{ w.node_count }} 个地图节点 · {{ w.enemy_count }} 个敌人
              </div>
            </button>
          </div>
        </div>
      </div>

      <div
        v-if="startError"
        class="rounded-xl border border-rose-500/40 bg-rose-500/15 px-3 py-2 text-xs text-rose-200"
      >
        {{ startError }}
      </div>

      <div class="flex flex-wrap items-center justify-between gap-3 border-t border-stone-800 pt-4">
        <span class="text-xs text-stone-400">
          开始新局会重置当前进度，人物卡、剧本与模型配置不受影响。
        </span>
        <button
          type="button"
          :disabled="store.isLoading"
          class="inline-flex items-center gap-2 rounded-xl bg-gradient-to-r from-amber-600 to-amber-500 px-6 py-2.5 text-sm font-bold text-stone-950 shadow-lg transition hover:from-amber-500 hover:to-amber-400 disabled:opacity-40"
          @click="handleStartNew"
        >
          <Sparkles class="h-4 w-4" />
          {{ store.isLoading ? '加载中...' : '开始新局' }}
        </button>
      </div>
    </section>

    <!-- Tab 2: 人物卡 CRUD -->
    <CharacterManager v-else-if="activeTab === 'characters'" />

    <!-- Tab 3: 世界观剧本 CRUD -->
    <WorldManager v-else-if="activeTab === 'worlds'" />

    <!-- Tab 4: DM 叙事提示词编辑（仅叙事层） -->
    <PromptManager v-else-if="activeTab === 'prompt'" />

    <!-- Tab 5: LLM 配置 CRUD & 热切换 -->
    <LLMManager v-else-if="activeTab === 'llm'" />
  </div>
</template>
