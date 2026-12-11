<script setup lang="ts">
import { Sparkles, Wand2, X } from 'lucide-vue-next'
import { computed, ref } from 'vue'
import { useGameStore } from '../stores/gameStore'
import { ATTR_LABELS, SYNERGY_ROLE_META, type Skill } from '../types/game'

const store = useGameStore()

const player = computed(() => store.snapshot?.player ?? null)
const choices = computed(() => player.value?.skill_reward_choices ?? [])
const currentSkills = computed(() => player.value?.skills ?? [])
const isFull = computed(() => currentSkills.value.length >= 4)
const pendingLootCount = computed(() => player.value?.inventory?.pending_loot?.length ?? 0)

// 先让玩家整理完战利品弹窗，再弹出技能三选一（避免弹窗重叠）
const isOpen = computed(
  () =>
    store.activeView === 'play' &&
    !store.isGameEnded &&
    pendingLootCount.value === 0 &&
    choices.value.length > 0,
)

const selectedSkill = ref<Skill | null>(null)

function handleChoose(skill: Skill) {
  if (!isFull.value) {
    void store.chooseSkillReward(skill.skill_id, null)
    return
  }
  selectedSkill.value = skill
}

function handleReplace(oldSkillId: string) {
  if (!selectedSkill.value) return
  void store.chooseSkillReward(selectedSkill.value.skill_id, oldSkillId)
  selectedSkill.value = null
}

function handleSkip() {
  selectedSkill.value = null
  void store.chooseSkillReward(null, null)
}
</script>

<template>
  <Teleport to="body">
    <div
      v-if="isOpen"
      class="fixed inset-0 z-50 flex items-center justify-center bg-[#1a1c2c]/80 p-4"
    >
      <div
        class="w-full max-w-3xl border-4 border-[#1a1c2c] bg-white shadow-[8px_8px_0_#1a1c2c]"
      >
        <div class="flex items-center justify-between border-b-4 border-[#1a1c2c] bg-[#1a1c2c] px-5 py-3 text-white">
          <div class="flex items-center gap-2">
            <Sparkles class="h-4 w-4 text-[#ffec27]" />
            <h2 class="font-serif-rpg text-sm font-bold text-[#ffec27]">
              战技领悟 · 三选一
            </h2>
          </div>
          <button
            type="button"
            class="inline-flex items-center gap-1 border-2 border-white/40 px-2.5 py-1 text-[11px] text-white/80 hover:border-[#ffec27] hover:text-[#ffec27]"
            :disabled="store.isCombatActing"
            @click="handleSkip"
          >
            <X class="h-3.5 w-3.5" />
            跳过（+2 补给 / -10 压力）
          </button>
        </div>

        <div class="p-5">
          <p class="mb-4 text-xs text-[#1a1c2c]/70">
            从以下 3 个不同流派的战技中挑选 1 个加入技能栏（或跳过换取远征补给与减压）。
          </p>

          <div class="grid gap-3.5 sm:grid-cols-3">
            <button
              v-for="sk in choices"
              :key="sk.skill_id"
              type="button"
              :disabled="store.isCombatActing"
              class="flex flex-col justify-between border-4 p-3.5 text-left shadow-[4px_4px_0_#1a1c2c] active:translate-x-[2px] active:translate-y-[2px] active:shadow-none"
              :class="
                selectedSkill?.skill_id === sk.skill_id
                  ? 'border-[#ff004d] bg-[#ffec27]'
                  : 'border-[#1a1c2c] bg-white hover:bg-[#ffec27]/50'
              "
              @click="handleChoose(sk)"
            >
              <div>
                <div class="flex items-center justify-between gap-2">
                  <span class="font-serif-rpg flex items-center gap-1.5 text-xs font-bold text-[#1a1c2c]">
                    <Wand2 class="h-3.5 w-3.5 text-[#ff004d]" />
                    {{ sk.name }}
                  </span>
                  <span class="font-mono-rpg bg-[#29adff] px-1.5 py-0.5 text-[10px] font-bold text-[#1a1c2c]">
                    {{ sk.mp_cost }} MP
                  </span>
                </div>
                <div class="mt-2 flex flex-wrap gap-1.5 text-[10px]">
                  <span class="border border-[#1a1c2c] bg-[#f4f4f4] px-1.5 py-0.5 font-bold text-[#1a1c2c]">
                    {{ ATTR_LABELS[sk.attr_name] ?? sk.attr_name }}
                  </span>
                  <span
                    class="border border-[#1a1c2c] px-1.5 py-0.5 font-bold"
                    :class="SYNERGY_ROLE_META[sk.synergy_role ?? 'setup'].badgeClass"
                  >
                    {{ SYNERGY_ROLE_META[sk.synergy_role ?? 'setup'].label }}
                  </span>
                  <span class="border border-[#1a1c2c] bg-white px-1.5 py-0.5 font-mono-rpg font-bold text-[#1a1c2c]/70">
                    CD {{ sk.cooldown ?? 1 }}
                  </span>
                </div>
                <p class="mt-1.5 text-[10.5px] font-bold text-[#ff004d]">
                  {{ SYNERGY_ROLE_META[sk.synergy_role ?? 'setup'].hint }}
                </p>
                <p class="mt-2.5 text-[11.5px] leading-relaxed text-[#1a1c2c]/80">
                  {{ sk.description }}
                </p>
              </div>
              <div class="mt-3 border-t-2 border-[#1a1c2c]/20 pt-2 text-right text-[11px] font-bold text-[#ff004d]">
                {{ isFull ? '点击选择替换 →' : '点击立即习得 →' }}
              </div>
            </button>
          </div>

          <!-- 技能栏已满 4 个时的替换选择区 -->
          <div
            v-if="isFull && selectedSkill"
            class="mt-4 border-4 border-[#ff004d] bg-[#f4f4f4] p-3.5"
          >
            <div class="text-xs font-bold text-[#1a1c2c]">
              技能栏已满（4/4），请选择要被「{{ selectedSkill.name }}」替换的旧技能：
            </div>
            <div class="mt-2.5 flex flex-wrap gap-2">
              <button
                v-for="oldSk in currentSkills"
                :key="oldSk.skill_id"
                type="button"
                :disabled="store.isCombatActing"
                class="border-2 border-[#1a1c2c] bg-white px-3 py-1.5 text-xs font-bold text-[#1a1c2c] shadow-[2px_2px_0_#1a1c2c] hover:bg-[#ff004d] hover:text-white"
                @click="handleReplace(oldSk.skill_id)"
              >
                替换「{{ oldSk.name }}」({{ oldSk.mp_cost }} MP)
              </button>
            </div>
          </div>
        </div>
      </div>
    </div>
  </Teleport>
</template>
