<script setup lang="ts">
import {
  ChevronRight,
  Compass,
  Cpu,
  FileText,
  Globe2,
  Play,
  Sliders,
  Sparkles,
  Swords,
  Users,
} from 'lucide-vue-next'
import { computed, ref, watch, watchEffect } from 'vue'
import { useGameStore } from '../../stores/gameStore'
import type { MapGenConfig } from '../../types/game'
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

// 玩家开局可自定义调节的地图生成参数
const mapNumLayers = ref(5)
const mapMinNodes = ref(2)
const mapMaxNodes = ref(3)
const mapEnemyStrength = ref(1.0)
const mapWeightTown = ref(15)
const mapWeightEvent = ref(42)
const mapWeightCombat = ref(43)

const mapTotalWeight = computed(() =>
  Math.max(1, mapWeightTown.value + mapWeightEvent.value + mapWeightCombat.value),
)
const mapStrengthLabel = computed(() => {
  const v = mapEnemyStrength.value
  if (v <= 0.75) return '轻松'
  if (v <= 1.1) return '标准'
  if (v <= 1.45) return '困难'
  return '噩梦'
})

watch(
  () => store.worlds.find((w) => w.world_id === selectedWorldId.value)?.map_config,
  (cfg) => {
    if (!cfg) return
    mapNumLayers.value = cfg.num_layers ?? 5
    mapMinNodes.value = cfg.min_nodes_per_layer ?? 2
    mapMaxNodes.value = cfg.max_nodes_per_layer ?? 3
    mapEnemyStrength.value = cfg.enemy_strength ?? 1.0
    mapWeightTown.value = Math.round((cfg.node_weights?.town ?? 0.15) * 100)
    mapWeightEvent.value = Math.round((cfg.node_weights?.event ?? 0.42) * 100)
    mapWeightCombat.value = Math.round((cfg.node_weights?.combat ?? 0.43) * 100)
  },
  { immediate: true },
)

function buildStartMapConfig(): MapGenConfig {
  const minN = Math.max(1, Math.min(4, Math.round(mapMinNodes.value)))
  const maxN = Math.max(minN, Math.min(4, Math.round(mapMaxNodes.value)))
  const sum = Math.max(1, mapWeightTown.value + mapWeightEvent.value + mapWeightCombat.value)
  return {
    num_layers: Math.max(3, Math.min(8, Math.round(mapNumLayers.value))),
    min_nodes_per_layer: minN,
    max_nodes_per_layer: maxN,
    enemy_strength: Number(Math.max(0.5, Math.min(2.0, mapEnemyStrength.value)).toFixed(2)),
    node_weights: {
      town: Number((mapWeightTown.value / sum).toFixed(3)),
      event: Number((mapWeightEvent.value / sum).toFixed(3)),
      combat: Number((mapWeightCombat.value / sum).toFixed(3)),
    },
  }
}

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
  { id: 'start', label: '开始新游戏', desc: '选择角色与剧本启程', icon: Compass },
  { id: 'characters', label: '人物卡', desc: '创建与分配六维属性', icon: Users },
  { id: 'worlds', label: '世界观剧本', desc: '管理或导入剧本配置', icon: Globe2 },
  { id: 'prompt', label: '叙事提示词', desc: '自定义 DM 行文风格', icon: FileText },
  { id: 'llm', label: '模型配置', desc: '管理与热切换 LLM', icon: Cpu },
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
      buildStartMapConfig(),
    )
  } catch (err) {
    startError.value = err instanceof Error ? err.message : '开启新局失败'
  }
}
</script>

<template>
  <!-- 经典 RPG 全屏主菜单：左侧竖排菜单轨 + 右侧全幅内容画布 -->
  <div class="flex min-h-screen w-full flex-col bg-[#0a0908] lg:h-screen lg:flex-row lg:overflow-hidden">
    <!-- 左侧竖排游戏主菜单轨 -->
    <aside
      class="flex shrink-0 flex-col justify-between border-b border-[#c8a05a]/25 bg-gradient-to-b from-[#13110e] to-[#0c0b09] lg:w-[276px] lg:border-b-0 lg:border-r"
    >
      <div>
        <!-- 游戏标题徽章 -->
        <div class="border-b border-[#e2ceae]/10 px-6 py-6">
          <div class="flex items-center gap-3">
            <div
              class="flex h-11 w-11 shrink-0 items-center justify-center border border-[#c8a05a]/60 bg-[#201910] text-[#ebcd91] shadow-[inset_0_2px_8px_rgba(0,0,0,0.75)]"
            >
              <Swords class="h-5 w-5" />
            </div>
            <div>
              <h1 class="font-serif-rpg text-xl font-bold tracking-[0.16em] text-[#f4e8d1]">
                PROJECT EVIL
              </h1>
              <p class="mt-0.5 text-[11px] text-[#8a7f71]">TRPG 确定性规则沙盒</p>
            </div>
          </div>

          <!-- 醒目的「继续游戏」主按钮（存档存在时显示） -->
          <button
            v-if="hasActiveSave"
            type="button"
            class="crpg-btn-brass mt-5 flex w-full items-center justify-between px-4 py-2.5 text-xs"
            @click="store.continueAdventure()"
          >
            <span class="inline-flex items-center gap-2">
              <Play class="h-3.5 w-3.5 fill-current" />
              继续当前对局
            </span>
            <span class="font-mono-rpg text-[10.5px] opacity-80">
              v{{ store.snapshot?.world.version }}
            </span>
          </button>
        </div>

        <!-- 经典 RPG 竖排菜单列表 -->
        <nav class="flex flex-row overflow-x-auto p-2 lg:flex-col lg:space-y-1 lg:overflow-visible lg:p-3">
          <button
            v-for="tab in tabs"
            :key="tab.id"
            type="button"
            class="group relative flex shrink-0 items-center justify-between px-3.5 py-2.5 text-left transition lg:w-full"
            :class="
              activeTab === tab.id
                ? 'border border-[#c8a05a]/45 bg-[#201a11] text-[#f4e7cd] shadow-[inset_3px_0_0_#c8a05a]'
                : 'border border-transparent text-[#988e7f] hover:bg-[#171512] hover:text-[#dfd6c7]'
            "
            @click="activeTab = tab.id"
          >
            <div class="flex items-center gap-2.5">
              <component
                :is="tab.icon"
                class="h-4 w-4 shrink-0"
                :class="activeTab === tab.id ? 'text-[#ebcd91]' : 'text-[#7c7265] group-hover:text-[#c8a05a]'"
              />
              <div>
                <div class="font-serif-rpg text-sm font-bold leading-tight">{{ tab.label }}</div>
                <div class="mt-0.5 hidden text-[10.5px] text-[#7c7265] lg:block">{{ tab.desc }}</div>
              </div>
            </div>
            <ChevronRight
              class="hidden h-3.5 w-3.5 transition lg:block"
              :class="activeTab === tab.id ? 'translate-x-0.5 text-[#c8a05a]' : 'opacity-0 group-hover:opacity-60'"
            />
          </button>
        </nav>
      </div>

      <!-- 底部模型连接状态卡 -->
      <div class="hidden border-t border-[#e2ceae]/10 p-4 lg:block">
        <button
          type="button"
          class="flex w-full items-center justify-between border px-3 py-2 text-left text-xs transition"
          :class="
            store.activeLLM
              ? 'border-[#4e8f6d]/40 bg-[#13221a] text-[#9ee0be] hover:border-[#67b88f]/70'
              : 'border-[#c2414b]/50 bg-[#241114] text-[#f3b6bc] hover:border-[#e35d67]'
          "
          @click="activeTab = 'llm'"
        >
          <div class="min-w-0">
            <div class="flex items-center gap-1.5 font-semibold">
              <Cpu class="h-3.5 w-3.5 shrink-0" />
              <span class="truncate">{{ store.activeLLM ? store.activeLLM.name : '未配置模型' }}</span>
            </div>
            <div class="font-mono-rpg mt-0.5 truncate text-[10.5px] opacity-75">
              {{ store.activeLLM ? store.activeLLM.model : '点击前往配置 LLM' }}
            </div>
          </div>
          <span
            class="h-2 w-2 shrink-0 rounded-full"
            :class="store.activeLLM ? 'bg-[#67b88f]' : 'bg-[#e35d67]'"
          />
        </button>
      </div>
    </aside>

    <!-- 右侧主内容舞台 -->
    <main class="min-h-0 flex-1 overflow-y-auto p-5 lg:p-8">
      <div class="mx-auto max-w-[1180px]">
        <!-- 页面：开始新游戏 -->
        <section v-if="activeTab === 'start'" class="space-y-6">
          <div class="border-b border-[#e2ceae]/12 pb-3.5">
            <h2 class="font-serif-rpg text-xl font-bold tracking-wide text-[#f2e7d3]">
              开始新游戏
            </h2>
            <p class="mt-1 text-xs text-[#8a7f71]">
              选择人物卡与世界观剧本，系统将按分层算法生成全新随机地图并开启冒险。
            </p>
          </div>

          <div class="grid gap-6 lg:grid-cols-2">
            <!-- 选择人物卡 -->
            <div class="space-y-3">
              <div class="flex items-center justify-between">
                <h3 class="font-serif-rpg text-sm font-bold text-[#ebcd91]">1. 选择人物卡</h3>
                <button
                  type="button"
                  class="text-xs text-[#c8a05a] transition hover:text-[#f2e5cb]"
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
                  class="border p-4 text-left transition"
                  :class="
                    selectedCharacterId === ch.profile_id
                      ? 'border-[#c8a05a]/80 bg-gradient-to-r from-[#231c12] to-[#161411] shadow-[inset_3px_0_0_#c8a05a]'
                      : 'border-[#e2ceae]/12 bg-[#12100e] hover:border-[#e2ceae]/25 hover:bg-[#171512]'
                  "
                  @click="selectedCharacterId = ch.profile_id"
                >
                  <div class="flex items-center justify-between gap-2">
                    <span class="font-serif-rpg text-base font-bold text-[#f2e7d3]">
                      {{ ch.name }}
                    </span>
                    <span class="font-mono-rpg text-xs text-[#988e7f]">
                      HP <strong class="text-[#e89ea4]">{{ ch.max_hp }}</strong> · MP
                      <strong class="text-[#9ec7ec]">{{ ch.max_mp }}</strong>
                    </span>
                  </div>
                  <p v-if="ch.bio" class="mt-1.5 text-xs leading-relaxed text-[#988e7f]">
                    {{ ch.bio }}
                  </p>
                  <div class="font-mono-rpg mt-3 grid grid-cols-6 gap-1.5 text-center text-[11px]">
                    <span class="border border-[#e2ceae]/10 bg-[#0a0908] py-1 text-[#dfd6c7]">
                      力 <strong class="text-[#ebcd91]">{{ ch.attributes.strength }}</strong>
                    </span>
                    <span class="border border-[#e2ceae]/10 bg-[#0a0908] py-1 text-[#dfd6c7]">
                      敏 <strong class="text-[#ebcd91]">{{ ch.attributes.dexterity }}</strong>
                    </span>
                    <span class="border border-[#e2ceae]/10 bg-[#0a0908] py-1 text-[#dfd6c7]">
                      智 <strong class="text-[#ebcd91]">{{ ch.attributes.intelligence }}</strong>
                    </span>
                    <span class="border border-[#e2ceae]/10 bg-[#0a0908] py-1 text-[#dfd6c7]">
                      运 <strong class="text-[#ebcd91]">{{ ch.attributes.fortune }}</strong>
                    </span>
                    <span class="border border-[#e2ceae]/10 bg-[#0a0908] py-1 text-[#dfd6c7]">
                      意 <strong class="text-[#ebcd91]">{{ ch.attributes.will }}</strong>
                    </span>
                    <span class="border border-[#e2ceae]/10 bg-[#0a0908] py-1 text-[#dfd6c7]">
                      耐 <strong class="text-[#ebcd91]">{{ ch.attributes.tolerance }}</strong>
                    </span>
                  </div>
                </button>
              </div>
            </div>

            <!-- 选择世界观剧本 -->
            <div class="space-y-3">
              <div class="flex items-center justify-between">
                <h3 class="font-serif-rpg text-sm font-bold text-[#ebcd91]">2. 选择世界观剧本</h3>
                <button
                  type="button"
                  class="text-xs text-[#c8a05a] transition hover:text-[#f2e5cb]"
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
                  class="border p-4 text-left transition"
                  :class="
                    selectedWorldId === w.world_id
                      ? 'border-[#c8a05a]/80 bg-gradient-to-r from-[#231c12] to-[#161411] shadow-[inset_3px_0_0_#c8a05a]'
                      : 'border-[#e2ceae]/12 bg-[#12100e] hover:border-[#e2ceae]/25 hover:bg-[#171512]'
                  "
                  @click="selectedWorldId = w.world_id"
                >
                  <div class="flex items-center justify-between gap-2">
                    <span class="font-serif-rpg text-base font-bold text-[#f2e7d3]">
                      {{ w.title }}
                    </span>
                    <span
                      class="border border-[#c8a05a]/40 bg-[#251d11] px-2 py-0.5 text-[10.5px] text-[#ebcd91]"
                    >
                      {{ w.genre }}
                    </span>
                  </div>
                  <p class="mt-1.5 text-xs leading-relaxed text-[#988e7f]">{{ w.goal }}</p>
                  <div class="font-mono-rpg mt-3 flex items-center gap-2 text-[11px] text-[#7c7265]">
                    <span>{{ w.map_config?.num_layers ?? 5 }} 层动态地图</span>
                    <span>·</span>
                    <span>每层 {{ w.map_config?.min_nodes_per_layer ?? 2 }}~{{ w.map_config?.max_nodes_per_layer ?? 3 }} 节点</span>
                    <span>·</span>
                    <span>LLM 生成节点与敌人</span>
                  </div>
                </button>
              </div>
            </div>
          </div>

          <!-- 3. 玩家自定义地图生成参数 -->
          <div class="crpg-panel space-y-3.5 p-5">
            <div class="flex flex-wrap items-center justify-between gap-2 border-b border-[#e2ceae]/12 pb-2.5">
              <h3 class="font-serif-rpg flex items-center gap-2 text-sm font-bold text-[#ebcd91]">
                <Sliders class="h-4 w-4 text-[#c8a05a]" />
                3. 地图生成参数（节点与敌人由 LLM 按所选世界观动态生成）
              </h3>
              <span class="font-mono-rpg text-[11px] text-[#8a7f71]">
                {{ mapNumLayers }} 层 · 每层 {{ mapMinNodes }}~{{ mapMaxNodes }} 节点 · 敌人强度 {{ mapEnemyStrength.toFixed(1) }}x
              </span>
            </div>

            <div class="grid gap-4 sm:grid-cols-2 lg:grid-cols-4">
              <label class="space-y-1">
                <div class="flex justify-between text-[11px] text-[#9a8f80]">
                  <span>地图层数</span>
                  <strong class="font-mono-rpg text-[#ebcd91]">{{ mapNumLayers }} 层</strong>
                </div>
                <input
                  v-model.number="mapNumLayers"
                  type="range"
                  min="3"
                  max="8"
                  step="1"
                  class="w-full accent-[#c8a05a]"
                />
              </label>

              <label class="space-y-1">
                <div class="flex justify-between text-[11px] text-[#9a8f80]">
                  <span>每层最少节点</span>
                  <strong class="font-mono-rpg text-[#ebcd91]">{{ mapMinNodes }} 个</strong>
                </div>
                <input
                  v-model.number="mapMinNodes"
                  type="range"
                  min="1"
                  max="4"
                  step="1"
                  class="w-full accent-[#c8a05a]"
                  @input="mapMaxNodes = Math.max(mapMaxNodes, mapMinNodes)"
                />
              </label>

              <label class="space-y-1">
                <div class="flex justify-between text-[11px] text-[#9a8f80]">
                  <span>每层最多节点</span>
                  <strong class="font-mono-rpg text-[#ebcd91]">{{ mapMaxNodes }} 个</strong>
                </div>
                <input
                  v-model.number="mapMaxNodes"
                  type="range"
                  :min="mapMinNodes"
                  max="4"
                  step="1"
                  class="w-full accent-[#c8a05a]"
                />
              </label>

              <label class="space-y-1">
                <div class="flex justify-between text-[11px] text-[#9a8f80]">
                  <span>敌人强度</span>
                  <strong class="font-mono-rpg text-[#f3a8ae]">
                    {{ mapEnemyStrength.toFixed(1) }}x ({{ mapStrengthLabel }})
                  </strong>
                </div>
                <input
                  v-model.number="mapEnemyStrength"
                  type="range"
                  min="0.5"
                  max="2.0"
                  step="0.1"
                  class="w-full accent-[#cf535d]"
                />
              </label>
            </div>

            <div class="grid gap-4 border-t border-[#e2ceae]/10 pt-3 sm:grid-cols-3">
              <label class="space-y-1">
                <div class="flex justify-between text-[11px] text-[#98d8b7]">
                  <span>城镇/休整节点权重</span>
                  <strong class="font-mono-rpg">
                    {{ Math.round((mapWeightTown / mapTotalWeight) * 100) }}%
                  </strong>
                </div>
                <input
                  v-model.number="mapWeightTown"
                  type="range"
                  min="0"
                  max="100"
                  step="5"
                  class="w-full accent-[#5aa882]"
                />
              </label>

              <label class="space-y-1">
                <div class="flex justify-between text-[11px] text-[#e7ca94]">
                  <span>奇遇/事件节点权重</span>
                  <strong class="font-mono-rpg">
                    {{ Math.round((mapWeightEvent / mapTotalWeight) * 100) }}%
                  </strong>
                </div>
                <input
                  v-model.number="mapWeightEvent"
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
                    {{ Math.round((mapWeightCombat / mapTotalWeight) * 100) }}%
                  </strong>
                </div>
                <input
                  v-model.number="mapWeightCombat"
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
            v-if="startError"
            class="border border-[#c2414b]/50 bg-[#261215] px-3.5 py-2 text-xs text-[#f3b6bc]"
          >
            {{ startError }}
          </div>

          <!-- 底部出征确认条 -->
          <div
            class="crpg-panel flex flex-wrap items-center justify-between gap-4 px-5 py-4"
          >
            <div class="space-y-0.5 text-xs">
              <div class="font-serif-rpg text-sm text-[#e8dcc6]">
                当前选择：
                <strong class="text-[#f4e7cd]">{{ selectedCharacter?.name ?? '未选角色' }}</strong>
                <span class="mx-1.5 text-[#c8a05a]">×</span>
                <strong class="text-[#f4e7cd]">《{{ selectedWorld?.title ?? '未选剧本' }}》</strong>
              </div>
              <p class="text-[11px] text-[#7c7265]">
                开始新局会重置当前对局进度，人物卡、剧本与模型配置不受影响。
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
    </main>
  </div>
</template>
