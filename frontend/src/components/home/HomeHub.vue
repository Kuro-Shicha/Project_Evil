<script setup lang="ts">
import {
  ChevronRight,
  Compass,
  Cpu,
  FileText,
  Globe2,
  Play,
  Sparkles,
  Swords,
  Users,
} from 'lucide-vue-next'
import { computed, ref, watch, watchEffect } from 'vue'
import { useGameStore } from '../../stores/gameStore'
import type { MapGenConfig } from '../../types/game'
import { createDefaultMapConfig } from '../../utils/gameFormat'
import CharacterManager from './CharacterManager.vue'
import LLMManager from './LLMManager.vue'
import MapConfigEditor from './MapConfigEditor.vue'
import PromptManager from './PromptManager.vue'
import WorldManager from './WorldManager.vue'

type HomeTab = 'start' | 'characters' | 'worlds' | 'prompt' | 'llm'

const store = useGameStore()
const activeTab = ref<HomeTab>('start')

const selectedCharacterId = ref('')
const selectedWorldId = ref('')
const startError = ref<string | null>(null)

const startMapConfig = ref<MapGenConfig>(createDefaultMapConfig())

watch(
  () => store.worlds.find((w) => w.world_id === selectedWorldId.value)?.map_config,
  (cfg) => {
    if (!cfg) return
    startMapConfig.value = createDefaultMapConfig(cfg)
  },
  { immediate: true },
)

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

const tabs: Array<{ id: HomeTab; label: string; desc: string; icon: unknown }> = [
  { id: 'start', label: '开始新游戏', desc: '选择角色与剧本', icon: Compass },
  { id: 'characters', label: '人物卡', desc: '创建与分配属性', icon: Users },
  { id: 'worlds', label: '世界观剧本', desc: '管理或导入剧本', icon: Globe2 },
  { id: 'prompt', label: '叙事风格', desc: '自定义行文风格', icon: FileText },
  { id: 'llm', label: '模型配置', desc: '管理与切换模型', icon: Cpu },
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
    await store.startAdventureWithProfile(
      selectedWorldId.value,
      selectedCharacterId.value,
      startMapConfig.value,
    )
  } catch (err) {
    startError.value = err instanceof Error ? err.message : '开启新局失败'
  }
}
</script>

<template>
  <!-- 全屏主菜单：左侧深色像素导航 + 右侧浅色内容区 -->
  <div class="flex min-h-screen w-full flex-col bg-[#f4f4f4] lg:h-screen lg:flex-row lg:overflow-hidden">
    <!-- 左侧导航栏（像素导航：靛蓝底 + 4px 红色右边界） -->
    <aside
      class="flex shrink-0 flex-col justify-between border-b-4 border-[#ff004d] bg-[#1a1c2c] lg:w-[260px] lg:border-b-0 lg:border-r-4"
    >
      <div>
        <div class="border-b-2 border-white/20 px-5 py-5">
          <div class="flex items-center gap-2.5">
            <Swords class="h-5 w-5 shrink-0 text-[#ffec27]" />
            <div>
              <h1 class="font-serif-rpg text-lg font-bold tracking-[0.12em] text-[#ffec27]">
                PROJECT EVIL
              </h1>
              <p class="mt-0.5 text-[11px] text-white/60">文字冒险沙盒</p>
            </div>
          </div>

          <button
            v-if="hasActiveSave"
            type="button"
            class="crpg-btn-brass mt-4 flex w-full items-center justify-between px-3.5 py-2 text-xs"
            @click="store.continueAdventure()"
          >
            <span class="inline-flex items-center gap-2">
              <Play class="h-3.5 w-3.5 fill-current" />
              继续对局
            </span>
            <span class="font-mono-rpg text-[10.5px] opacity-80">
              v{{ store.snapshot?.world.version }}
            </span>
          </button>
        </div>

        <nav class="flex flex-row overflow-x-auto p-2 lg:flex-col lg:space-y-0.5 lg:overflow-visible lg:p-2.5">
          <button
            v-for="tab in tabs"
            :key="tab.id"
            type="button"
            class="group flex shrink-0 items-center justify-between border-l-4 px-3 py-2.5 text-left lg:w-full"
            :class="
              activeTab === tab.id
                ? 'border-l-[#ffec27] bg-white/10 text-[#ffec27]'
                : 'border-l-transparent text-white/60 hover:bg-[#29adff] hover:text-white'
            "
            @click="activeTab = tab.id"
          >
            <div class="flex items-center gap-2.5">
              <component
                :is="tab.icon"
                class="h-4 w-4 shrink-0"
                :class="activeTab === tab.id ? 'text-[#ffec27]' : 'text-white/45 group-hover:text-white'"
              />
              <div>
                <div class="font-serif-rpg text-sm font-bold leading-tight">{{ tab.label }}</div>
                <div class="mt-0.5 hidden text-[10.5px] text-white/45 lg:block">{{ tab.desc }}</div>
              </div>
            </div>
            <ChevronRight
              class="hidden h-3.5 w-3.5 lg:block"
              :class="activeTab === tab.id ? 'text-[#ffec27]' : 'opacity-0 group-hover:opacity-100'"
            />
          </button>
        </nav>
      </div>

      <!-- 底部模型入口（仅在未配置模型时高亮警示，不放无意义绿点） -->
      <div class="hidden border-t-2 border-white/20 p-3.5 lg:block">
        <button
          type="button"
          class="flex w-full items-center justify-between border-2 px-3 py-2 text-left text-xs"
          :class="
            store.activeLLM
              ? 'border-white/40 text-white hover:border-[#ffec27] hover:text-[#ffec27]'
              : 'border-[#ff004d] bg-[#ff004d] text-white hover:bg-[#29adff]'
          "
          @click="activeTab = 'llm'"
        >
          <div class="min-w-0">
            <div class="flex items-center gap-1.5 font-medium">
              <Cpu class="h-3.5 w-3.5 shrink-0" />
              <span class="truncate">{{ store.activeLLM ? store.activeLLM.name : '未配置模型' }}</span>
            </div>
            <div class="font-mono-rpg mt-0.5 truncate text-[10.5px] opacity-60">
              {{ store.activeLLM ? store.activeLLM.model : '点击前往配置' }}
            </div>
          </div>
        </button>
      </div>
    </aside>

    <!-- 右侧主内容区 -->
    <main class="min-h-0 flex-1 overflow-y-auto p-5 lg:p-8">
      <div class="mx-auto max-w-[1140px]">
        <!-- 页面：开始新游戏 -->
        <section v-if="activeTab === 'start'" class="space-y-6">
          <div class="border-b-4 border-[#1a1c2c] pb-3.5">
            <h2 class="font-serif-rpg text-xl font-bold text-[#1a1c2c]">
              开始新游戏
            </h2>
            <p class="mt-1 text-xs text-[#1a1c2c]/60">
              选择人物卡与剧本，生成新地图并开始。
            </p>
          </div>

          <div class="grid gap-8 lg:grid-cols-2">
            <!-- 选择人物卡 -->
            <div class="space-y-2.5">
              <div class="flex items-center justify-between border-b-2 border-[#1a1c2c] pb-2">
                <h3 class="font-serif-rpg text-sm font-bold text-[#ff004d]">1. 选择人物卡</h3>
                <button
                  type="button"
                  class="text-xs text-[#1a1c2c]/60 hover:text-[#ff004d]"
                  @click="activeTab = 'characters'"
                >
                  管理人物卡 →
                </button>
              </div>

              <div class="divide-y-2 divide-[#1a1c2c]/20 border-b-2 border-[#1a1c2c]/20">
                <button
                  v-for="ch in store.characters"
                  :key="ch.profile_id"
                  type="button"
                  class="w-full border-l-4 px-3.5 py-3 text-left"
                  :class="
                    selectedCharacterId === ch.profile_id
                      ? 'border-l-[#ff004d] bg-white'
                      : 'border-l-transparent hover:bg-[#ffec27]/40'
                  "
                  @click="selectedCharacterId = ch.profile_id"
                >
                  <div class="flex items-center justify-between gap-2">
                    <span class="font-serif-rpg text-sm font-bold text-[#1a1c2c]">
                      {{ ch.name }}
                    </span>
                    <span class="font-mono-rpg text-xs text-[#1a1c2c]/60">
                      HP <strong class="text-[#ff004d]">{{ ch.max_hp }}</strong> · MP
                      <strong class="bg-[#29adff] px-1 text-white">{{ ch.max_mp }}</strong>
                    </span>
                  </div>
                  <p v-if="ch.bio" class="mt-1 text-xs leading-relaxed text-[#1a1c2c]/60">
                    {{ ch.bio }}
                  </p>
                  <div class="font-mono-rpg mt-2 flex flex-wrap gap-x-3 gap-y-0.5 text-[11px] text-[#1a1c2c]/60">
                    <span>力 <strong class="text-[#ff004d]">{{ ch.attributes.strength }}</strong></span>
                    <span>敏 <strong class="text-[#ff004d]">{{ ch.attributes.dexterity }}</strong></span>
                    <span>智 <strong class="text-[#ff004d]">{{ ch.attributes.intelligence }}</strong></span>
                    <span>运 <strong class="text-[#ff004d]">{{ ch.attributes.fortune }}</strong></span>
                    <span>意 <strong class="text-[#ff004d]">{{ ch.attributes.will }}</strong></span>
                    <span>耐 <strong class="text-[#ff004d]">{{ ch.attributes.tolerance }}</strong></span>
                  </div>
                </button>
              </div>
            </div>

            <!-- 选择世界观剧本 -->
            <div class="space-y-2.5">
              <div class="flex items-center justify-between border-b-2 border-[#1a1c2c] pb-2">
                <h3 class="font-serif-rpg text-sm font-bold text-[#ff004d]">2. 选择剧本</h3>
                <button
                  type="button"
                  class="text-xs text-[#1a1c2c]/60 hover:text-[#ff004d]"
                  @click="activeTab = 'worlds'"
                >
                  管理剧本 →
                </button>
              </div>

              <div class="divide-y-2 divide-[#1a1c2c]/20 border-b-2 border-[#1a1c2c]/20">
                <button
                  v-for="w in store.worlds"
                  :key="w.world_id"
                  type="button"
                  class="w-full border-l-4 px-3.5 py-3 text-left"
                  :class="
                    selectedWorldId === w.world_id
                      ? 'border-l-[#ff004d] bg-white'
                      : 'border-l-transparent hover:bg-[#ffec27]/40'
                  "
                  @click="selectedWorldId = w.world_id"
                >
                  <div class="flex items-center justify-between gap-2">
                    <span class="font-serif-rpg text-sm font-bold text-[#1a1c2c]">
                      {{ w.title }}
                    </span>
                    <span class="text-[11px] text-[#1a1c2c]/60">
                      {{ w.genre }}
                    </span>
                  </div>
                  <p class="mt-1 text-xs leading-relaxed text-[#1a1c2c]/60">{{ w.goal }}</p>
                  <div class="font-mono-rpg mt-2 flex items-center gap-2 text-[11px] text-[#1a1c2c]/45">
                    <span>{{ w.map_config?.num_layers ?? 9 }} 层</span>
                    <span>·</span>
                    <span>每层 {{ w.map_config?.min_nodes_per_layer ?? 2 }}~{{ w.map_config?.max_nodes_per_layer ?? 4 }} 节点</span>
                  </div>
                </button>
              </div>
            </div>
          </div>

          <!-- 3. 地图参数 -->
          <MapConfigEditor
            v-model="startMapConfig"
            title="3. 地图参数"
            :show-summary="true"
          />

          <div
            v-if="startError"
            class="border-4 border-[#ff004d] bg-white px-3.5 py-2 text-xs font-bold text-[#ff004d]"
          >
            {{ startError }}
          </div>

          <!-- 底部确认栏 -->
          <div
            class="flex flex-wrap items-center justify-between gap-4 border-t-4 border-[#1a1c2c] pt-4"
          >
            <div class="space-y-0.5 text-xs">
              <div class="font-serif-rpg text-sm text-[#1a1c2c]">
                <strong>{{ selectedCharacter?.name ?? '未选角色' }}</strong>
                <span class="mx-1.5 text-[#1a1c2c]/45">/</span>
                <strong>《{{ selectedWorld?.title ?? '未选剧本' }}》</strong>
              </div>
              <p class="text-[11px] text-[#1a1c2c]/60">
                开始新局会重置当前对局进度，人物卡、剧本与模型配置保留。
              </p>
            </div>

            <button
              type="button"
              :disabled="store.isLoading"
              class="crpg-btn-brass inline-flex items-center gap-2 px-6 py-2 text-sm disabled:opacity-40"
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
    </main>
  </div>
</template>
