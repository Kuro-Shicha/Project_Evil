<script setup lang="ts">
import { X } from 'lucide-vue-next'
import type { Skill } from '../types/game'

withDefaults(
  defineProps<{
    pendingSkill: Skill
    skills: Skill[]
    variant?: 'panel' | 'combat'
  }>(),
  {
    variant: 'panel',
  },
)

const emit = defineEmits<{
  learn: [pendingSkillId: string, replaceSkillId: string]
  discard: [pendingSkillId: string]
}>()
</script>

<template>
  <div
    :class="
      variant === 'combat'
        ? 'mt-2.5 border-t-2 border-[#1a1c2c]/20 pt-2.5 text-xs text-[#1a1c2c]'
        : 'mt-2 border-2 border-[#1a1c2c] bg-[#ffec27] p-2 text-[11px] text-[#1a1c2c]'
    "
  >
    <div class="flex items-center justify-between gap-2">
      <span>
        领悟新技能「{{ pendingSkill.name }}」({{ pendingSkill.mp_cost }} MP) — 选择替换：
      </span>
      <button
        type="button"
        class="inline-flex items-center gap-0.5 font-bold text-[#1a1c2c]/60 hover:text-[#ff004d]"
        :class="variant === 'combat' ? 'text-[11px]' : 'text-[10px]'"
        @click="emit('discard', pendingSkill.skill_id)"
      >
        <X v-if="variant === 'panel'" class="h-3 w-3" />
        放弃
      </button>
    </div>
    <p
      class="mt-0.5 text-[#1a1c2c]/60"
      :class="variant === 'combat' ? 'text-[11px]' : 'text-[10px]'"
    >
      {{ pendingSkill.description }}
    </p>
    <div class="flex flex-wrap" :class="variant === 'combat' ? 'mt-2 gap-2' : 'mt-1.5 gap-1.5'">
      <button
        v-for="oldSkill in skills"
        :key="`rep-${oldSkill.skill_id}`"
        type="button"
        class="border-2 border-[#1a1c2c] bg-white px-2 py-0.5 font-bold text-[#1a1c2c] hover:bg-[#29adff] hover:text-white"
        :class="
          variant === 'combat'
            ? 'text-[11px] shadow-[2px_2px_0_#1a1c2c] active:translate-x-[2px] active:translate-y-[2px] active:shadow-none'
            : 'text-[10.5px]'
        "
        @click="emit('learn', pendingSkill.skill_id, oldSkill.skill_id)"
      >
        替换「{{ oldSkill.name }}」
      </button>
    </div>
  </div>
</template>
