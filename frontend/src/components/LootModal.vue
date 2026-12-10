<script setup lang="ts">
import { PackageOpen, RotateCw, Trash2, X } from 'lucide-vue-next'
import { computed, reactive } from 'vue'
import { useGameStore } from '../stores/gameStore'
import { ATTR_LABELS, RARITY_META, type Item } from '../types/game'
import TarkovInventory from './TarkovInventory.vue'

const store = useGameStore()

const pendingLoot = computed(() => store.snapshot?.player?.inventory?.pending_loot ?? [])
const isOpen = computed(() => store.activeView === 'play' && pendingLoot.value.length > 0)

// 记录每件待拾取道具在弹窗里的预览旋转方向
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
      class="fixed inset-0 z-50 flex items-center justify-center bg-black/75 p-4 backdrop-blur-sm"
    >
      <div
        class="max-h-[92vh] w-full max-w-4xl overflow-y-auto rounded-2xl border border-amber-500/40 bg-[#121116] p-5 shadow-2xl"
      >
        <!-- 标题 -->
        <div class="flex items-center justify-between border-b border-stone-800 pb-3">
          <div class="flex items-center gap-2.5">
            <div
              class="flex h-9 w-9 items-center justify-center rounded-xl border border-amber-500/40 bg-amber-500/15 text-amber-300"
            >
              <PackageOpen class="h-5 w-5" />
            </div>
            <div>
              <h2 class="font-serif-rpg text-lg font-bold text-amber-100">
                获得物品（{{ pendingLoot.length }} 件）
              </h2>
              <p class="text-xs text-stone-400">
                拖动左侧物品放入右侧格子，按
                <kbd class="rounded border border-stone-700 bg-stone-900 px-1 font-mono text-[10px]">R</kbd>
                旋转方向。
              </p>
            </div>
          </div>

          <button
            type="button"
            title="放弃剩余战利品并关闭"
            class="rounded-lg p-1.5 text-stone-400 hover:bg-stone-800 hover:text-stone-100"
            @click="store.clearLoot()"
          >
            <X class="h-5 w-5" />
          </button>
        </div>

        <!-- 双栏：左侧战利品区 -> 右侧塔科夫物品栏 -->
        <div class="mt-4 grid gap-5 md:grid-cols-[1fr_auto]">
          <!-- 左栏：新获得的道具 -->
          <div class="space-y-2.5">
            <div class="text-xs font-semibold text-stone-300">
              待拾取道具（按住卡片拖入右侧格子）
            </div>

            <div
              v-for="item in pendingLoot"
              :key="item.item_id"
              draggable="true"
              class="cursor-grab rounded-xl border p-3 transition hover:brightness-110 active:cursor-grabbing"
              :class="RARITY_META[item.rarity].cardClass"
              @dragstart="handleLootDragStart($event, item)"
              @dragend="handleLootDragEnd"
            >
              <div class="flex items-start justify-between gap-2">
                <div>
                  <div class="flex items-center gap-2">
                    <span class="text-sm font-bold">{{ item.name }}</span>
                    <span
                      class="rounded px-1.5 py-0.5 text-[10px] font-medium"
                      :class="RARITY_META[item.rarity].badgeClass"
                    >
                      {{ RARITY_META[item.rarity].label }}
                    </span>
                    <span class="font-mono text-[11px] opacity-80">
                      {{ getDims(item).w }}×{{ getDims(item).h }} 格
                    </span>
                  </div>
                  <p class="mt-1 text-xs opacity-80">{{ item.description }}</p>
                  <div
                    v-if="Object.keys(item.modifiers).length > 0"
                    class="mt-1.5 font-mono text-xs text-emerald-300"
                  >
                    携带效果：{{ formatMods(item.modifiers) }}
                  </div>
                </div>

                <!-- 占地形状微缩预览 + 旋转/放弃 -->
                <div class="flex flex-col items-end gap-2">
                  <div
                    class="grid gap-0.5 rounded bg-black/40 p-1"
                    :style="{
                      gridTemplateColumns: `repeat(${getDims(item).w}, 10px)`,
                    }"
                  >
                    <div
                      v-for="n in getDims(item).w * getDims(item).h"
                      :key="n"
                      class="h-2.5 w-2.5 rounded-[2px] bg-amber-400/80"
                    />
                  </div>
                  <div class="flex items-center gap-1">
                    <button
                      v-if="item.width !== item.height"
                      type="button"
                      title="旋转方向"
                      class="inline-flex items-center gap-1 rounded-md border border-stone-600/80 bg-black/40 px-2 py-0.5 text-[11px] hover:border-amber-400"
                      @click.stop="toggleLootRotate(item.item_id)"
                    >
                      <RotateCw class="h-3 w-3" />
                      旋转
                    </button>
                    <button
                      type="button"
                      title="放弃此道具"
                      class="inline-flex items-center gap-1 rounded-md border border-stone-600/80 bg-black/40 px-2 py-0.5 text-[11px] text-rose-300 hover:border-rose-400"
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
          <div class="rounded-xl border border-stone-800 bg-stone-950/90 p-3.5">
            <TarkovInventory :cell-size="52" />
          </div>
        </div>

        <!-- 底部按钮 -->
        <div class="mt-5 flex items-center justify-between border-t border-stone-800 pt-3">
          <span class="text-xs text-stone-500">
            放入物品栏后即时生效，可随时在左侧面板移动或删除。
          </span>
          <button
            type="button"
            class="rounded-xl border border-stone-700 bg-stone-900 px-4 py-2 text-xs text-stone-300 hover:border-rose-500/50 hover:text-rose-200"
            @click="store.clearLoot()"
          >
            放弃剩余并关闭
          </button>
        </div>
      </div>
    </div>
  </Teleport>
</template>
