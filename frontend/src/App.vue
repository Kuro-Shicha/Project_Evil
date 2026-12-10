<script setup lang="ts">
import { AlertTriangle, ArrowLeft, Compass, Cpu, RotateCcw } from 'lucide-vue-next'
import { computed, onMounted, ref, watch } from 'vue'
import CharacterPanel from './components/CharacterPanel.vue'
import LootModal from './components/LootModal.vue'
import NarrativeFeed from './components/NarrativeFeed.vue'
import PhaserStage from './components/PhaserStage.vue'
import SettlementModal from './components/SettlementModal.vue'
import HomeHub from './components/home/HomeHub.vue'
import { useGameStore } from './stores/gameStore'

const store = useGameStore()
const worldMeta = computed(() => store.snapshot?.world_meta ?? null)
const worldState = computed(() => store.snapshot?.world ?? null)
const isPlayerDead = computed(() => store.snapshot?.player?.is_alive === false)
const settlementDismissed = ref(false)

const showSettlement = computed(
  () =>
    store.activeView === 'play' &&
    isPlayerDead.value &&
    !store.isStreaming &&
    !settlementDismissed.value,
)

// 角色复活/重置或重新进入对局时重置弹窗关闭标记
watch(
  () => [isPlayerDead.value, store.activeView],
  ([dead]) => {
    if (!dead) {
      settlementDismissed.value = false
    }
  },
)

onMounted(() => {
  store.bootstrap()
})
</script>

<template>
  <!-- 后端断连全局警示横幅 -->
  <div
    v-if="store.connectionError"
    class="mx-auto mt-2.5 flex max-w-[1640px] items-center justify-between border border-[#c2414b]/55 bg-[#241114] px-4 py-2 text-xs text-[#f3b6bc]"
  >
    <span class="flex items-center gap-2">
      <AlertTriangle class="h-4 w-4 text-[#e06c75]" />
      {{ store.connectionError }}
    </span>
    <button
      type="button"
      class="border border-[#c2414b]/60 bg-[#32171b] px-3 py-1 text-[11px] font-medium text-[#f8d0d4] transition hover:bg-[#461f25]"
      @click="store.bootstrap()"
    >
      重试连接
    </button>
  </div>

  <!-- 主界面大厅 -->
  <HomeHub v-if="store.activeView === 'home'" />

  <!-- 左右对开 CRPG 桌面工作台：左侧 [地图舞台 + 角色/行囊坞]，右侧 [全高叙事长卷] -->
  <div
    v-else
    class="mx-auto flex min-h-screen max-w-[1680px] flex-col gap-2.5 p-2.5 md:p-3.5 lg:h-screen lg:overflow-hidden"
  >
    <!-- 顶部古典眉栏 -->
    <header
      class="crpg-panel flex shrink-0 flex-wrap items-center justify-between gap-3 px-4 py-2"
    >
      <div class="flex min-w-0 flex-wrap items-center gap-3">
        <div class="flex items-center gap-2">
          <span
            class="border border-[#c59f60]/45 bg-[#c59f60]/12 px-2 py-0.5 text-[11px] font-semibold tracking-wider text-[#e5c78e]"
          >
            {{ worldMeta?.genre || '暗黑奇幻' }}
          </span>
          <h1 class="font-serif-rpg truncate text-[15px] font-bold tracking-[0.08em] text-[#f0e6d3]">
            {{ worldMeta?.title || '未知世界' }}
          </h1>
        </div>

        <span
          v-if="worldMeta?.goal"
          class="hidden max-w-[520px] items-center gap-1.5 truncate border-l border-[#e0ceb1]/15 pl-3 text-xs text-[#9a8f80] xl:inline-flex"
          :title="worldMeta.goal"
        >
          <Compass class="h-3.5 w-3.5 shrink-0 text-[#c59f60]/80" />
          <span class="truncate">{{ worldMeta.goal }}</span>
        </span>
      </div>

      <div class="flex items-center gap-2">
        <div
          v-if="worldState"
          class="font-mono-rpg hidden items-center gap-2 border border-[#e0ceb1]/12 bg-[#0c0b09] px-2.5 py-1 text-[11px] text-[#9a8f80] md:inline-flex"
        >
          <span>探索 #{{ worldState.action_count }}</span>
          <span class="text-[#665d52]">·</span>
          <span>v{{ worldState.version }}</span>
        </div>

        <span
          v-if="store.activeLLM"
          class="hidden items-center gap-1.5 border border-[#4e8f6d]/40 bg-[#16251d] px-2.5 py-1 text-[11px] text-[#9ad5b6] sm:inline-flex"
        >
          <Cpu class="h-3 w-3 text-[#67b88f]" />
          {{ store.activeLLM.name }}
        </span>

        <button
          type="button"
          :disabled="store.isStreaming || store.isLoading"
          title="重置当前对局"
          class="crpg-btn-ghost inline-flex items-center gap-1.5 px-2.5 py-1 text-xs disabled:opacity-40"
          @click="store.resetWorld()"
        >
          <RotateCcw class="h-3.5 w-3.5" />
          <span class="hidden sm:inline">重置</span>
        </button>

        <button
          type="button"
          :disabled="store.isStreaming"
          class="crpg-btn-ghost inline-flex items-center gap-1.5 px-3 py-1 text-xs font-medium disabled:opacity-40"
          @click="store.backToHome()"
        >
          <ArrowLeft class="h-3.5 w-3.5" />
          返回大厅
        </button>
      </div>
    </header>

    <!-- 双主栏对开区域 -->
    <div
      class="grid min-h-0 flex-1 grid-cols-1 gap-3 lg:grid-cols-[minmax(420px,45%)_1fr] xl:grid-cols-[minmax(460px,43%)_1fr]"
    >
      <!-- 左翼：上方星图舞台 + 下方角色与行囊档案坞 -->
      <div class="flex min-h-0 flex-col gap-3">
        <PhaserStage />
        <CharacterPanel class="min-h-0 flex-1" />
      </div>

      <!-- 右翼：极乐迪斯科式全高沉浸叙事书卷 -->
      <NarrativeFeed
        class="min-h-[540px] lg:min-h-0"
        @open-settlement="settlementDismissed = false"
      />
    </div>

    <LootModal />
    <SettlementModal
      :open="showSettlement"
      @close="settlementDismissed = true"
    />
  </div>
</template>
