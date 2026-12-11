<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { Sliders } from 'lucide-vue-next'
import type { MapGenConfig } from '../../types/game'
import { createDefaultMapConfig } from '../../utils/gameFormat'

const DEFAULT_MAP_CONFIG = createDefaultMapConfig()

const props = withDefaults(
  defineProps<{
    modelValue: MapGenConfig
    title?: string
    showSummary?: boolean
    compact?: boolean
  }>(),
  {
    title: '地图参数',
    showSummary: false,
    compact: false,
  },
)

const emit = defineEmits<{
  (e: 'update:modelValue', value: MapGenConfig): void
}>()

const numLayers = ref(DEFAULT_MAP_CONFIG.num_layers)
const minNodes = ref(DEFAULT_MAP_CONFIG.min_nodes_per_layer)
const maxNodes = ref(DEFAULT_MAP_CONFIG.max_nodes_per_layer)
const enemyStrength = ref(DEFAULT_MAP_CONFIG.enemy_strength)
const weightTown = ref(Math.round(DEFAULT_MAP_CONFIG.node_weights.town * 100))
const weightEvent = ref(Math.round(DEFAULT_MAP_CONFIG.node_weights.event * 100))
const weightCombat = ref(Math.round(DEFAULT_MAP_CONFIG.node_weights.combat * 100))

let syncingFromProp = false

watch(
  () => props.modelValue,
  (cfg) => {
    if (!cfg) return
    syncingFromProp = true
    numLayers.value = cfg.num_layers ?? DEFAULT_MAP_CONFIG.num_layers
    minNodes.value = cfg.min_nodes_per_layer ?? DEFAULT_MAP_CONFIG.min_nodes_per_layer
    maxNodes.value = cfg.max_nodes_per_layer ?? DEFAULT_MAP_CONFIG.max_nodes_per_layer
    enemyStrength.value = cfg.enemy_strength ?? DEFAULT_MAP_CONFIG.enemy_strength
    weightTown.value = Math.round((cfg.node_weights?.town ?? 0.15) * 100)
    weightEvent.value = Math.round((cfg.node_weights?.event ?? 0.42) * 100)
    weightCombat.value = Math.round((cfg.node_weights?.combat ?? 0.43) * 100)
    syncingFromProp = false
  },
  { immediate: true, deep: true },
)

const totalWeight = computed(() =>
  Math.max(1, weightTown.value + weightEvent.value + weightCombat.value),
)

const strengthLabel = computed(() => {
  const v = enemyStrength.value
  if (v <= 0.75) return '轻松'
  if (v <= 1.1) return '标准'
  if (v <= 1.45) return '困难'
  return '噩梦'
})

function emitConfig() {
  if (syncingFromProp) return
  const minN = Math.max(1, Math.min(4, Math.round(minNodes.value)))
  const maxN = Math.max(minN, Math.min(4, Math.round(maxNodes.value)))
  if (maxNodes.value < minN) maxNodes.value = minN
  const sum = Math.max(1, weightTown.value + weightEvent.value + weightCombat.value)
  emit('update:modelValue', {
    num_layers: Math.max(3, Math.min(16, Math.round(numLayers.value))),
    min_nodes_per_layer: minN,
    max_nodes_per_layer: maxN,
    enemy_strength: Number(Math.max(0.5, Math.min(2.0, enemyStrength.value)).toFixed(2)),
    node_weights: {
      town: Number((weightTown.value / sum).toFixed(3)),
      event: Number((weightEvent.value / sum).toFixed(3)),
      combat: Number((weightCombat.value / sum).toFixed(3)),
    },
  })
}

watch(
  [numLayers, minNodes, maxNodes, enemyStrength, weightTown, weightEvent, weightCombat],
  emitConfig,
)
</script>

<template>
  <div
    :class="
      compact
        ? 'space-y-3.5 border-t-2 border-[#1a1c2c] pt-4'
        : 'space-y-4 border-t-4 border-[#1a1c2c] pt-5'
    "
  >
    <div class="flex flex-wrap items-center justify-between gap-2">
      <h3
        class="font-serif-rpg flex items-center gap-2 font-bold text-[#ff004d]"
        :class="compact ? 'text-xs' : 'text-sm'"
      >
        <Sliders :class="compact ? 'h-3.5 w-3.5' : 'h-4 w-4'" class="text-[#ff004d]" />
        {{ title }}
      </h3>
      <span v-if="showSummary" class="font-mono-rpg text-[11px] text-[#1a1c2c]/60">
        {{ numLayers }} 层 · 每层 {{ minNodes }}~{{ maxNodes }} 节点 · 强度
        {{ enemyStrength.toFixed(1) }}x
      </span>
    </div>

    <div
      class="grid gap-4"
      :class="compact ? 'sm:grid-cols-3' : 'sm:grid-cols-2 lg:grid-cols-4'"
    >
      <label class="space-y-1">
        <div class="flex justify-between text-[11px] text-[#1a1c2c]/60">
          <span>{{ compact ? '总层数' : '地图层数' }}</span>
          <strong class="font-mono-rpg text-[#ff004d]">{{ numLayers }} 层</strong>
        </div>
        <input
          v-model.number="numLayers"
          type="range"
          min="3"
          max="16"
          step="1"
          class="w-full accent-[#ff004d]"
        />
      </label>

      <label class="space-y-1">
        <div class="flex justify-between text-[11px] text-[#1a1c2c]/60">
          <span>每层最少节点</span>
          <strong class="font-mono-rpg text-[#ff004d]">{{ minNodes }} 个</strong>
        </div>
        <input
          v-model.number="minNodes"
          type="range"
          min="1"
          max="4"
          step="1"
          class="w-full accent-[#ff004d]"
          @input="maxNodes = Math.max(maxNodes, minNodes)"
        />
      </label>

      <label class="space-y-1">
        <div class="flex justify-between text-[11px] text-[#1a1c2c]/60">
          <span>每层最多节点</span>
          <strong class="font-mono-rpg text-[#ff004d]">{{ maxNodes }} 个</strong>
        </div>
        <input
          v-model.number="maxNodes"
          type="range"
          :min="minNodes"
          max="4"
          step="1"
          class="w-full accent-[#ff004d]"
        />
      </label>

      <label v-if="!compact" class="space-y-1">
        <div class="flex justify-between text-[11px] text-[#1a1c2c]/60">
          <span>敌人强度</span>
          <strong class="font-mono-rpg text-[#ff004d]">
            {{ enemyStrength.toFixed(1) }}x ({{ strengthLabel }})
          </strong>
        </div>
        <input
          v-model.number="enemyStrength"
          type="range"
          min="0.5"
          max="2.0"
          step="0.1"
          class="w-full accent-[#ff004d]"
        />
      </label>
    </div>

    <label v-if="compact" class="block space-y-1">
      <div class="flex justify-between text-[11px] text-[#1a1c2c]/60">
        <span>敌人强度倍率</span>
        <strong class="font-mono-rpg text-[#ff004d]">
          {{ enemyStrength.toFixed(1) }}x · {{ strengthLabel }}
        </strong>
      </div>
      <input
        v-model.number="enemyStrength"
        type="range"
        min="0.5"
        max="2.0"
        step="0.1"
        class="w-full accent-[#ff004d]"
      />
    </label>

    <div
      class="grid gap-4 sm:grid-cols-3"
      :class="compact ? '' : 'border-t-2 border-[#1a1c2c]/20 pt-3'"
    >
      <label class="space-y-1">
        <div class="flex justify-between text-[11px] text-[#1a1c2c]/60">
          <span class="border-l-4 border-[#00e436] pl-1.5 font-bold text-[#1a1c2c]">城镇权重</span>
          <strong class="font-mono-rpg text-[#1a1c2c]">
            {{ Math.round((weightTown / totalWeight) * 100) }}%
          </strong>
        </div>
        <input
          v-model.number="weightTown"
          type="range"
          min="0"
          max="100"
          step="5"
          class="w-full accent-[#00e436]"
        />
      </label>

      <label class="space-y-1">
        <div class="flex justify-between text-[11px] text-[#1a1c2c]/60">
          <span class="border-l-4 border-[#ffec27] pl-1.5 font-bold text-[#1a1c2c]">事件权重</span>
          <strong class="font-mono-rpg text-[#1a1c2c]">
            {{ Math.round((weightEvent / totalWeight) * 100) }}%
          </strong>
        </div>
        <input
          v-model.number="weightEvent"
          type="range"
          min="0"
          max="100"
          step="5"
          class="w-full accent-[#ffec27]"
        />
      </label>

      <label class="space-y-1">
        <div class="flex justify-between text-[11px] text-[#1a1c2c]/60">
          <span class="border-l-4 border-[#ff004d] pl-1.5 font-bold text-[#1a1c2c]">战斗权重</span>
          <strong class="font-mono-rpg text-[#1a1c2c]">
            {{ Math.round((weightCombat / totalWeight) * 100) }}%
          </strong>
        </div>
        <input
          v-model.number="weightCombat"
          type="range"
          min="0"
          max="100"
          step="5"
          class="w-full accent-[#ff004d]"
        />
      </label>
    </div>
  </div>
</template>
