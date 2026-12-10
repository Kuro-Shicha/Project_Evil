<script setup lang="ts">
import { PackageOpen, RotateCw, Trash2, X } from 'lucide-vue-next'
import { computed, reactive } from 'vue'
import { useGameStore } from '../stores/gameStore'
import { ATTR_LABELS, RARITY_META, type Item } from '../types/game'
import TarkovInventory from './TarkovInventory.vue'

const store = useGameStore()

const pendingLoot = computed(() => store.snapshot?.player?.inventory?.pending_loot ?? [])
const isOpen = computed(
  () =>
    store.activeView === 'play' &&
    Boolean(store.snapshot?.player?.is_alive) &&
    pendingLoot.value.length > 0,
)

const lootRotatedMap = reactive<Record<string, boolean>>({})

function getDims(item: Item) {
  const rot = Boolean(lootRotatedMap[item.item_id])
  return {
    rotated: rot,
    w: rot ? item.height : item.width,
    h: rot ? item.width : item.height,
  }
}

function toggleLootRotate(itemId: string) {
  lootRotatedMap[itemId] = !lootRotatedMap[itemId]
}

function handleLootDragStart(e: DragEvent, item: Item) {
  const { rotated } = getDims(item)
  store.setDragging({
    source: 'loot',
    item,
    rotated,
  })
  if (e.dataTransfer) {
    e.dataTransfer.effectAllowed = 'move'
    e.dataTransfer.setData('text/plain', item.item_id)
  }
}

function handleLootDragEnd() {
  store.setDragging(null)
}

function formatMods(mods: Record<string, number>): string {
  return Object.entries(mods)
    .map(([k, v]) => `${ATTR_LABELS[k] ?? k}${v > 0 ? `+${v}` : v}`)
    .join(' · ')
}
</script>

<template>
  <Teleport to="body">
    <div
      v-if="isOpen"
      class="fixed inset-0 z-50 flex items-center justify-center bg-black/80 p-4 backdrop-blur-[2px]"
    >
      <div class="crpg-panel-ornate max-h-[92vh] w-full max-w-4xl overflow-y-auto p-5 md:p-6">
        <!-- 弹窗抬头 -->
        <div class="flex items-center justify-between border-b border-[#e0ceb1]/14 pb-3.5">
          <div class="flex items-center gap-3">
            <div
              class="flex h-10 w-10 items-center justify-center border border-[#c59f60]/55 bg-[#221b11] text-[#e5c78e]"
            >
              <PackageOpen class="h-5 w-5" />
            </div>
            <div>
              <h2 class="font-serif-rpg text-lg font-bold text-[#f3e6cc]">
                获得物品（{{ pendingLoot.length }} 件）
              </h2>
            </div>
          </div>

          <button
            type="button"
            title="放弃剩余战利品并关闭"
            class="crpg-btn-ghost p-1.5 text-[#9a8f80]"
            @click="store.clearLoot()"
          >
            <X class="h-5 w-5" />
          </button>
        </div>

        <p class="mt-3 text-xs text-[#9a8f80]">
          拖动左侧物品放入右侧格子，按
          <kbd class="font-mono-rpg border border-[#e0ceb1]/20 bg-[#0b0a08] px-1.5 py-0.5 text-[10.5px] text-[#e5c78e]">R</kbd>
          键旋转方向。
        </p>

        <!-- 双栏：左侧待拾取清单 -> 右侧行囊格位 -->
        <div class="mt-4 grid gap-5 md:grid-cols-[1fr_auto]">
          <div class="space-y-2.5">
            <div class="crpg-kicker">待拾取道具</div>

            <div
              v-for="item in pendingLoot"
              :key="item.item_id"
              draggable="true"
              class="cursor-grab border p-3.5 transition hover:brightness-110 active:cursor-grabbing"
              :class="RARITY_META[item.rarity].cardClass"
              @dragstart="handleLootDragStart($event, item)"
              @dragend="handleLootDragEnd"
            >
              <div class="flex items-start justify-between gap-3">
                <div class="space-y-1">
                  <div class="flex flex-wrap items-center gap-2">
                    <span class="font-serif-rpg text-sm font-bold">{{ item.name }}</span>
                    <span
                      class="px-1.5 py-0.5 text-[10px] font-medium"
                      :class="RARITY_META[item.rarity].badgeClass"
                    >
                      {{ RARITY_META[item.rarity].label }}
                    </span>
                    <span class="font-mono-rpg text-[11px] opacity-80">
                      {{ getDims(item).w }}×{{ getDims(item).h }} 格
                    </span>
                  </div>
                  <p class="text-xs leading-relaxed opacity-85">{{ item.description }}</p>
                  <div
                    v-if="Object.keys(item.modifiers).length > 0"
                    class="font-mono-rpg pt-1 text-xs text-[#98d8b7]"
                  >
                    携带效果：{{ formatMods(item.modifiers) }}
                  </div>
                </div>

                <!-- 占地微缩图与快捷操作 -->
                <div class="flex shrink-0 flex-col items-end gap-2">
                  <div
                    class="grid gap-0.5 border border-[#e0ceb1]/15 bg-[#0a0907] p-1"
                    :style="{
                      gridTemplateColumns: `repeat(${getDims(item).w}, 10px)`,
                    }"
                  >
                    <div
                      v-for="n in getDims(item).w * getDims(item).h"
                      :key="n"
                      class="h-2.5 w-2.5 bg-[#c59f60]/85"
                    />
                  </div>
                  <div class="flex items-center gap-1">
                    <button
                      v-if="item.width !== item.height"
                      type="button"
                      class="crpg-btn-ghost inline-flex items-center gap-1 px-2 py-0.5 text-[11px]"
                      @click.stop="toggleLootRotate(item.item_id)"
                    >
                      <RotateCw class="h-3 w-3" />
                      旋转
                    </button>
                    <button
                      type="button"
                      class="inline-flex items-center gap-1 border border-[#c2414b]/45 bg-[#241114] px-2 py-0.5 text-[11px] text-[#f3b6bc] hover:border-[#e06c75]"
                      @click.stop="store.discardLoot(item.item_id)"
                    >
                      <Trash2 class="h-3 w-3" />
                      放弃
                    </button>
                  </div>
                </div>
              </div>
            </div>
          </div>

          <!-- 右栏：塔科夫 6×5 物品栏 -->
          <div class="crpg-inset p-3.5">
            <TarkovInventory :cell-size="48" :show-inspector="false" />
          </div>
        </div>

        <!-- 底部收尾栏 -->
        <div class="mt-5 flex flex-wrap items-center justify-between gap-2 border-t border-[#e0ceb1]/12 pt-3.5">
          <span class="text-xs text-[#7c7265]">
            放入物品栏后即时生效，可随时在左侧面板移动或删除。
          </span>
          <button
            type="button"
            class="crpg-btn-ghost px-4 py-2 text-xs hover:border-[#c2414b]/60 hover:text-[#f3b6bc]"
            @click="store.clearLoot()"
          >
            放弃剩余并关闭
          </button>
        </div>
      </div>
    </div>
  </Teleport>
</template>
