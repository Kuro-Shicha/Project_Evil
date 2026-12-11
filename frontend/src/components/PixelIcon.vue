<script setup lang="ts">
import { computed } from 'vue'

const props = withDefaults(defineProps<{ icon?: number[][]; size?: number }>(), {
  icon: () => [],
  size: 32,
})

const PALETTE = ['', '#1a1c2c', '#ffffff', '#ff004d', '#00e436', '#29adff', '#ffec27']

const rects = computed(() => {
  const out: { x: number; y: number; fill: string }[] = []
  for (let y = 0; y < props.icon.length; y++) {
    const row = props.icon[y]
    for (let x = 0; x < row.length; x++) {
      const v = row[x]
      if (v > 0 && v < PALETTE.length) out.push({ x, y, fill: PALETTE[v] })
    }
  }
  return out
})
</script>

<template>
  <svg
    v-if="rects.length"
    :width="size"
    :height="size"
    viewBox="0 0 8 8"
    shape-rendering="crispEdges"
    aria-hidden="true"
  >
    <rect
      v-for="(r, i) in rects"
      :key="i"
      :x="r.x"
      :y="r.y"
      width="1"
      height="1"
      :fill="r.fill"
    />
  </svg>
</template>