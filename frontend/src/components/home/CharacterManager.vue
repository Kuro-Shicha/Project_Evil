<script setup lang="ts">
import { Dices, Pencil, Plus, Trash2, User } from 'lucide-vue-next'
import { computed, reactive, ref } from 'vue'
import { useGameStore } from '../../stores/gameStore'
import { ATTR_LABELS, type AttrKey, type CharacterProfile } from '../../types/game'

const store = useGameStore()

const attrKeys: AttrKey[] = [
  'strength',
  'dexterity',
  'intelligence',
  'fortune',
  'will',
  'tolerance',
]

const editingId = ref<string | null>(null)
const formName = ref('')
const formBio = ref('')
const allocation = reactive<Record<AttrKey, number>>({
  strength: 15,
  dexterity: 15,
  intelligence: 10,
  fortune: 10,
  will: 5,
  tolerance: 5,
})
const statusMsg = ref<string | null>(null)
const errorMsg = ref<string | null>(null)
const saving = ref(false)

const usedPoints = computed(() =>
  attrKeys.reduce((sum, key) => sum + allocation[key], 0),
)
const remainingPoints = computed(() => 60 - usedPoints.value)
const previewHp = computed(() => 60 + (30 + allocation.tolerance))
const previewMp = computed(() => 20 + Math.floor((30 + allocation.intelligence) / 2))

function resetForm() {
  editingId.value = null
  formName.value = ''
  formBio.value = ''
  allocation.strength = 15
  allocation.dexterity = 15
  allocation.intelligence = 10
  allocation.fortune = 10
  allocation.will = 5
  allocation.tolerance = 5
  errorMsg.value = null
  statusMsg.value = null
}

function startEdit(profile: CharacterProfile) {
  editingId.value = profile.profile_id
  formName.value = profile.name
  formBio.value = profile.bio
  for (const key of attrKeys) {
    allocation[key] = profile.allocation[key] ?? 0
  }
  errorMsg.value = null
  statusMsg.value = null
}

function adjust(key: AttrKey, delta: number) {
  const next = allocation[key] + delta
  if (next < 0 || next > 70) return
  if (delta > 0 && remainingPoints.value < delta) return
  allocation[key] = next
}

function randomize() {
  for (const key of attrKeys) allocation[key] = 0
  let left = 60
  while (left > 0) {
    const key = attrKeys[Math.floor(Math.random() * attrKeys.length)]
    const step = Math.min(left, 5)
    if (allocation[key] + step <= 70) {
      allocation[key] += step
      left -= step
    }
  }
}

async function handleSave() {
  errorMsg.value = null
  statusMsg.value = null
  if (!formName.value.trim()) {
    errorMsg.value = '请输入角色名称'
    return
  }
  if (remainingPoints.value !== 0) {
    errorMsg.value = `自由属性点必须恰好分配 60 点（当前剩余 ${remainingPoints.value} 点）`
    return
  }

  saving.value = true
  try {
    await store.saveCharacter(
      {
        name: formName.value.trim(),
        bio: formBio.value.trim(),
        allocation: { ...allocation },
      },
      editingId.value ?? undefined,
    )
    statusMsg.value = editingId.value ? '人物卡已更新' : '新人物卡已保存'
    resetForm()
  } catch (err) {
    errorMsg.value = err instanceof Error ? err.message : '保存失败'
  } finally {
    saving.value = false
  }
}

async function handleDelete(profile: CharacterProfile) {
  errorMsg.value = null
  statusMsg.value = null
  try {
    await store.removeCharacter(profile.profile_id)
    if (editingId.value === profile.profile_id) resetForm()
    statusMsg.value = `已删除人物卡「${profile.name}」`
  } catch (err) {
    errorMsg.value = err instanceof Error ? err.message : '删除失败'
  }
}
</script>

<template>
  <div class="grid gap-4 lg:grid-cols-[1fr_1.15fr]">
    <!-- 左侧：已有人物卡列表 -->
    <div class="space-y-3 rounded-2xl border border-stone-800 bg-stone-950/80 p-4">
      <div class="flex items-center justify-between">
        <h3 class="font-serif-rpg text-base font-bold text-amber-100">
          人物卡库 ({{ store.characters.length }})
        </h3>
        <button
          type="button"
          class="inline-flex items-center gap-1 rounded-lg border border-amber-500/40 bg-amber-500/15 px-2.5 py-1 text-xs text-amber-200 hover:bg-amber-500/25"
          @click="resetForm"
        >
          <Plus class="h-3.5 w-3.5" />
          新建人物卡
        </button>
      </div>

      <div v-if="store.characters.length === 0" class="py-8 text-center text-xs text-stone-500">
        还没有人物卡，在右侧创建你的第一位冒险者吧。
      </div>

      <div class="space-y-2.5">
        <div
          v-for="ch in store.characters"
          :key="ch.profile_id"
          class="rounded-xl border p-3 transition"
          :class="
            editingId === ch.profile_id
              ? 'border-amber-500/70 bg-amber-500/10'
              : 'border-stone-800 bg-stone-900/60 hover:border-stone-700'
          "
        >
          <div class="flex items-start justify-between gap-2">
            <div class="flex items-center gap-2">
              <div
                class="flex h-8 w-8 items-center justify-center rounded-lg border border-amber-500/30 bg-amber-500/10 text-amber-300"
              >
                <User class="h-4 w-4" />
              </div>
              <div>
                <div class="font-serif-rpg text-sm font-bold text-stone-100">{{ ch.name }}</div>
                <div class="font-mono text-[11px] text-stone-400">
                  HP {{ ch.max_hp }} · MP {{ ch.max_mp }}
                </div>
              </div>
            </div>

            <div class="flex items-center gap-1">
              <button
                type="button"
                title="编辑"
                class="rounded-lg border border-stone-700 p-1.5 text-stone-300 hover:border-amber-500/50 hover:text-amber-200"
                @click="startEdit(ch)"
              >
                <Pencil class="h-3.5 w-3.5" />
              </button>
              <button
                type="button"
                title="删除"
                class="rounded-lg border border-stone-700 p-1.5 text-stone-400 hover:border-rose-500/50 hover:text-rose-300"
                @click="handleDelete(ch)"
              >
                <Trash2 class="h-3.5 w-3.5" />
              </button>
            </div>
          </div>

          <p v-if="ch.bio" class="mt-2 text-xs text-stone-400">{{ ch.bio }}</p>

          <div class="mt-2.5 grid grid-cols-3 gap-1.5 font-mono text-[11px]">
            <span
              v-for="key in attrKeys"
              :key="key"
              class="rounded-md bg-stone-950/80 px-2 py-1 text-stone-300"
            >
              {{ ATTR_LABELS[key] }} <strong class="text-amber-200">{{ ch.attributes[key] }}</strong>
            </span>
          </div>
        </div>
      </div>
    </div>

    <!-- 右侧：新建 / 编辑人物卡表单 -->
    <div class="space-y-4 rounded-2xl border border-stone-800 bg-stone-950/80 p-4">
      <div class="flex items-center justify-between border-b border-stone-800 pb-2.5">
        <h3 class="font-serif-rpg text-base font-bold text-stone-100">
          {{ editingId ? '编辑人物卡' : '创建新人物卡' }}
        </h3>
        <button
          type="button"
          class="inline-flex items-center gap-1 rounded-lg border border-stone-700 bg-stone-900 px-2.5 py-1 text-xs text-stone-300 hover:border-amber-500/50 hover:text-amber-200"
          @click="randomize"
        >
          <Dices class="h-3.5 w-3.5" />
          随机分配 60 点
        </button>
      </div>

      <div class="grid gap-3 sm:grid-cols-2">
        <label class="space-y-1">
          <span class="text-xs text-stone-400">角色姓名 *</span>
          <input
            v-model="formName"
            type="text"
            maxlength="24"
            placeholder="例如：黑鸦·林恩"
            class="w-full rounded-xl border border-stone-700 bg-stone-900 px-3 py-2 text-sm text-stone-100 outline-none focus:border-amber-500"
          />
        </label>
        <div class="flex flex-col justify-end rounded-xl border border-stone-800 bg-stone-900/60 px-3 py-2 font-mono text-xs">
          <div class="text-stone-400">
            剩余自由点数：
            <strong :class="remainingPoints === 0 ? 'text-emerald-400' : 'text-amber-300'">
              {{ remainingPoints }} / 60
            </strong>
          </div>
          <div class="mt-0.5 text-stone-500">
            初始 HP <strong class="text-rose-300">{{ previewHp }}</strong> · MP
            <strong class="text-sky-300">{{ previewMp }}</strong>
          </div>
        </div>
      </div>

      <label class="block space-y-1">
        <span class="text-xs text-stone-400">角色简介（选填）</span>
        <input
          v-model="formBio"
          type="text"
          maxlength="200"
          placeholder="一句话描述角色出身或性格..."
          class="w-full rounded-xl border border-stone-700 bg-stone-900 px-3 py-2 text-sm text-stone-100 outline-none focus:border-amber-500"
        />
      </label>

      <div class="grid gap-2 sm:grid-cols-2">
        <div
          v-for="key in attrKeys"
          :key="key"
          class="flex items-center justify-between rounded-xl border border-stone-800 bg-stone-900/70 px-3 py-2"
        >
          <div>
            <div class="text-xs font-medium text-stone-200">{{ ATTR_LABELS[key] }}</div>
            <div class="font-mono text-[11px] text-stone-400">
              30 + {{ allocation[key] }} =
              <strong class="text-amber-200">{{ 30 + allocation[key] }}</strong>
            </div>
          </div>
          <div class="flex items-center gap-1 font-mono text-xs">
            <button
              type="button"
              class="h-7 w-7 rounded-lg border border-stone-700 bg-stone-950 text-stone-300 hover:border-amber-500/50"
              @click="adjust(key, -5)"
            >
              -5
            </button>
            <button
              type="button"
              class="h-7 w-7 rounded-lg border border-stone-700 bg-stone-950 text-stone-300 hover:border-amber-500/50"
              @click="adjust(key, -1)"
            >
              -1
            </button>
            <button
              type="button"
              class="h-7 w-7 rounded-lg border border-stone-700 bg-stone-950 text-stone-300 hover:border-amber-500/50"
              @click="adjust(key, 1)"
            >
              +1
            </button>
            <button
              type="button"
              class="h-7 w-7 rounded-lg border border-stone-700 bg-stone-950 text-stone-300 hover:border-amber-500/50"
              @click="adjust(key, 5)"
            >
              +5
            </button>
          </div>
        </div>
      </div>

      <div
        v-if="errorMsg"
        class="rounded-xl border border-rose-500/40 bg-rose-500/15 px-3 py-2 text-xs text-rose-200"
      >
        {{ errorMsg }}
      </div>
      <div
        v-if="statusMsg"
        class="rounded-xl border border-emerald-500/40 bg-emerald-500/15 px-3 py-2 text-xs text-emerald-200"
      >
        {{ statusMsg }}
      </div>

      <div class="flex justify-end gap-2">
        <button
          v-if="editingId"
          type="button"
          class="rounded-xl border border-stone-700 px-4 py-2 text-xs text-stone-300 hover:bg-stone-800"
          @click="resetForm"
        >
          取消编辑
        </button>
        <button
          type="button"
          :disabled="saving || remainingPoints !== 0"
          class="rounded-xl bg-gradient-to-r from-amber-600 to-amber-500 px-5 py-2 text-xs font-bold text-stone-950 hover:from-amber-500 hover:to-amber-400 disabled:opacity-40"
          @click="handleSave"
        >
          {{ saving ? '保存中...' : editingId ? '保存修改' : '创建人物卡' }}
        </button>
      </div>
    </div>
  </div>
</template>
