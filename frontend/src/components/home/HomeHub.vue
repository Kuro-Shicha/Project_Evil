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
const selectedCharacter = computed(
  () => store.characters.find((c) => c.profile_id === selectedCharacterId.value) ?? null,
)
const selectedWorld = computed(
  () => store.worlds.find((w) => w.world_id === selectedWorldId.value) ?? null,
)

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
    startError.value = '请先在「人物卡」中创建并选择一张人物卡'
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
  <div class="mx-auto flex min-h-screen max-w-[1360px] flex-col gap-5 px-4 py-6 md:px-8 md:py-8">
    <!-- 典籍扉页顶栏 -->
    <header class="crpg-panel-ornate flex flex-wrap items-center justify-between gap-4 px-6 py-5">
      <div class="flex items-center gap-4">
        <div
          class="flex h-12 w-12 items-center justify-center border border-[#c59f60]/55 bg-[#1d1811] text-[#e5c78e] shadow-inner"
        >
          <Swords class="h-5 w-5" />
        </div>
        <div>
          <h1 class="font-serif-rpg text-2xl font-bold tracking-[0.16em] text-[#f3e7cf]">
            PROJECT EVIL
          </h1>
          <p class="mt-0.5 text-xs text-[#9a8f80]">
            TRPG 沙盒 · 剧本、人物卡与模型管理
          </p>
        </div>
      </div>

      <div class="flex flex-wrap items-center gap-2.5">
        <button
          type="button"
          class="inline-flex items-center gap-1.5 border px-3 py-1.5 text-xs transition"
          :class="
            store.activeLLM
              ? 'border-[#4e8f6d]/45 bg-[#15241c] text-[#a3dec0] hover:border-[#67b88f]/70'
              : 'border-[#c2414b]/50 bg-[#261215] text-[#f3b6bc] hover:border-[#e06c75]'
          "
          @click="activeTab = 'llm'"
        >
          <Cpu class="h-3.5 w-3.5" />
          <span v-if="store.activeLLM">
            {{ store.activeLLM.name }}
            <span class="font-mono-rpg ml-1 opacity-75">({{ store.activeLLM.model }})</span>
          </span>
          <span v-else>未配置模型</span>
        </button>

        <button
          v-if="hasActiveSave"
          type="button"
          class="crpg-btn-ghost inline-flex items-center gap-2 border-[#c59f60]/55 bg-[#221c13] px-4 py-1.5 text-xs font-semibold text-[#f2e4c7]"
          @click="store.continueAdventure()"
        >
          <Play class="h-3.5 w-3.5 text-[#e5c78e]" />
          继续当前对局 (v{{ store.snapshot?.world.version }})
        </button>
      </div>
    </header>

    <!-- 罗马数字章节导航栏 -->
    <nav class="flex flex-wrap border-b border-[#e0ceb1]/14 bg-[#12100d] px-2">
      <button
        v-for="tab in tabs"
        :key="tab.id"
        type="button"
        class="relative inline-flex items-center gap-2 px-4 py-3 text-xs font-medium tracking-wide transition"
        :class="
          activeTab === tab.id
            ? 'text-[#f3e6cc]'
            : 'text-[#8a7f71] hover:text-[#d5cbb9]'
        "
        @click="activeTab = tab.id"
      >
        <component :is="tab.icon" class="h-3.5 w-3.5 opacity-85" />
        <span>{{ tab.label }}</span>
        <span
          v-if="activeTab === tab.id"
          class="absolute inset-x-2 bottom-0 h-[2px] bg-[#c59f60]"
        />
      </button>
    </nav>

    <!-- 章节 I：开启远征 -->
    <section v-if="activeTab === 'start'" class="crpg-panel space-y-6 p-6">
      <div class="grid gap-6 lg:grid-cols-2">
        <!-- 左卷：人物名册遴选 -->
        <div class="space-y-3.5">
          <div class="flex items-center justify-between border-b border-[#e0ceb1]/12 pb-2.5">
            <h2 class="font-serif-rpg text-base font-bold text-[#f0e5d1]">1. 选择人物卡</h2>
            <button
              type="button"
              class="text-xs text-[#c59f60] transition hover:text-[#f0e2c6]"
              @click="activeTab = 'characters'"
            >
              管理人物卡 →
            </button>
          </div>

          <div class="grid gap-2.5">
            <button
              v-for="ch in store.characters"
              :key="ch.profile_id"
              type="button"
              class="relative border p-4 text-left transition"
              :class="
                selectedCharacterId === ch.profile_id
                  ? 'border-[#c59f60]/80 bg-gradient-to-r from-[#231c13] to-[#171410] shadow-[inset_3px_0_0_#c59f60]'
                  : 'border-[#e0ceb1]/10 bg-[#110f0d] hover:border-[#e0ceb1]/25 hover:bg-[#161411]'
              "
              @click="selectedCharacterId = ch.profile_id"
            >
              <div class="flex items-center justify-between gap-2">
                <span class="font-serif-rpg text-base font-bold text-[#f2e7d3]">{{ ch.name }}</span>
                <span class="font-mono-rpg text-xs text-[#9a8f80]">
                  HP <strong class="text-[#e69ca2]">{{ ch.max_hp }}</strong> · MP
                  <strong class="text-[#9ec7ec]">{{ ch.max_mp }}</strong>
                </span>
              </div>
              <p v-if="ch.bio" class="mt-1.5 text-xs leading-relaxed text-[#9a8f80]">
                {{ ch.bio }}
              </p>
              <div class="font-mono-rpg mt-3 grid grid-cols-6 gap-1.5 text-center text-[11px]">
                <span class="border border-[#e0ceb1]/10 bg-[#0b0a08] py-1 text-[#dfd6c7]">
                  力 <strong class="text-[#e5c78e]">{{ ch.attributes.strength }}</strong>
                </span>
                <span class="border border-[#e0ceb1]/10 bg-[#0b0a08] py-1 text-[#dfd6c7]">
                  敏 <strong class="text-[#e5c78e]">{{ ch.attributes.dexterity }}</strong>
                </span>
                <span class="border border-[#e0ceb1]/10 bg-[#0b0a08] py-1 text-[#dfd6c7]">
                  智 <strong class="text-[#e5c78e]">{{ ch.attributes.intelligence }}</strong>
                </span>
                <span class="border border-[#e0ceb1]/10 bg-[#0b0a08] py-1 text-[#dfd6c7]">
                  运 <strong class="text-[#e5c78e]">{{ ch.attributes.fortune }}</strong>
                </span>
                <span class="border border-[#e0ceb1]/10 bg-[#0b0a08] py-1 text-[#dfd6c7]">
                  意 <strong class="text-[#e5c78e]">{{ ch.attributes.will }}</strong>
                </span>
                <span class="border border-[#e0ceb1]/10 bg-[#0b0a08] py-1 text-[#dfd6c7]">
                  耐 <strong class="text-[#e5c78e]">{{ ch.attributes.tolerance }}</strong>
                </span>
              </div>
            </button>
          </div>
        </div>

        <!-- 右卷：世界观剧本择定 -->
        <div class="space-y-3.5">
          <div class="flex items-center justify-between border-b border-[#e0ceb1]/12 pb-2.5">
            <h2 class="font-serif-rpg text-base font-bold text-[#f0e5d1]">2. 选择世界观剧本</h2>
            <button
              type="button"
              class="text-xs text-[#c59f60] transition hover:text-[#f0e2c6]"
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
              class="relative border p-4 text-left transition"
              :class="
                selectedWorldId === w.world_id
                  ? 'border-[#c59f60]/80 bg-gradient-to-r from-[#231c13] to-[#171410] shadow-[inset_3px_0_0_#c59f60]'
                  : 'border-[#e0ceb1]/10 bg-[#110f0d] hover:border-[#e0ceb1]/25 hover:bg-[#161411]'
              "
              @click="selectedWorldId = w.world_id"
            >
              <div class="flex items-center justify-between gap-2">
                <span class="font-serif-rpg text-base font-bold text-[#f2e7d3]">{{ w.title }}</span>
                <span
                  class="border border-[#c59f60]/40 bg-[#261e13] px-2 py-0.5 text-[10.5px] text-[#e5c78e]"
                >
                  {{ w.genre }}
                </span>
              </div>
              <p class="mt-1.5 text-xs leading-relaxed text-[#9a8f80]">{{ w.goal }}</p>
              <div class="font-mono-rpg mt-3 flex items-center gap-2 text-[11px] text-[#7c7265]">
                <span>{{ w.node_count }} 节点</span>
                <span>·</span>
                <span>{{ w.enemy_count }} 敌人</span>
              </div>
            </button>
          </div>
        </div>
      </div>

      <div
        v-if="startError"
        class="border border-[#c2414b]/50 bg-[#261215] px-3.5 py-2 text-xs text-[#f3b6bc]"
      >
        {{ startError }}
      </div>

      <!-- 底部远征契约结算栏 -->
      <div
        class="flex flex-wrap items-center justify-between gap-4 border-t border-[#e0ceb1]/12 bg-[#0f0e0b] px-4 py-3.5"
      >
        <div class="space-y-0.5 text-xs">
          <div class="font-serif-rpg text-sm text-[#e8dcc6]">
            当前选择：
            <strong class="text-[#f3e5c8]">{{ selectedCharacter?.name ?? '未选角色' }}</strong>
            <span class="mx-1.5 text-[#c59f60]">×</span>
            <strong class="text-[#f3e5c8]">《{{ selectedWorld?.title ?? '未选剧本' }}》</strong>
          </div>
          <p class="text-[11px] text-[#7c7265]">
            开始新局会重置当前进度，人物卡、剧本与模型配置不受影响。
          </p>
        </div>

        <button
          type="button"
          :disabled="store.isLoading"
          class="crpg-btn-brass inline-flex items-center gap-2 px-7 py-2.5 text-sm disabled:opacity-40"
          @click="handleStartNew"
        >
          <Sparkles class="h-4 w-4" />
          {{ store.isLoading ? '加载中...' : '开始新局' }}
        </button>
      </div>
    </section>

    <CharacterManager v-else-if="activeTab === 'characters'" />
    <WorldManager v-else-if="activeTab === 'worlds'" />
    <PromptManager v-else-if="activeTab === 'prompt'" />
    <LLMManager v-else-if="activeTab === 'llm'" />
  </div>
</template>
