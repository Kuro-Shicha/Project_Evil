<script setup lang="ts">
import { AlertTriangle } from 'lucide-vue-next'
import { onMounted } from 'vue'
import CharacterPanel from './components/CharacterPanel.vue'
import LootModal from './components/LootModal.vue'
import NarrativeFeed from './components/NarrativeFeed.vue'
import NodeMap from './components/NodeMap.vue'
import HomeHub from './components/home/HomeHub.vue'
import { useGameStore } from './stores/gameStore'

const store = useGameStore()

onMounted(() => {
  store.bootstrap()
})
</script>

<template>
  <!-- 后端断连全局提示 -->
  <div
    v-if="store.connectionError"
    class="mx-auto mt-3 flex max-w-[1440px] items-center justify-between rounded-xl border border-rose-500/40 bg-rose-950/60 px-4 py-2.5 text-xs text-rose-200"
  >
    <span class="flex items-center gap-2">
      <AlertTriangle class="h-4 w-4 text-rose-400" />
      {{ store.connectionError }}
    </span>
    <button
      type="button"
      class="rounded-lg border border-rose-400/50 px-2.5 py-1 hover:bg-rose-500/20"
      @click="store.bootstrap()"
    >
      重试连接
    </button>
  </div>

  <!-- 主界面大厅（人物卡 CRUD / 世界观 CRUD / LLM 配置与热切换 / 开启冒险） -->
  <HomeHub v-if="store.activeView === 'home'" />

  <!-- 冒险交互界面 -->
  <div v-else class="mx-auto flex h-screen max-w-[1440px] flex-col gap-3 p-3 md:p-4">
    <div class="grid min-h-0 flex-1 grid-cols-1 gap-3 lg:grid-cols-[310px_1fr]">
      <CharacterPanel class="min-h-0 overflow-y-auto" />
      <main class="flex min-h-0 flex-col gap-3">
        <NodeMap />
        <NarrativeFeed />
      </main>
    </div>
    <!-- 战利品拾取弹窗（支持拖拽放入塔科夫格子） -->
    <LootModal />
  </div>
</template>
