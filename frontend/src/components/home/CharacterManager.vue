<script setup lang="ts">
import { Dices, Pencil, Plus, Trash2, User } from 'lucide-vue-next'
import { computed, onMounted, reactive, ref, watch } from 'vue'
import { previewCharacterStats, type CharacterPreviewStats } from '../../api/client'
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

// 所有衍生数值（基础值、总点数、最终六维、HP/MP 上限）均由后端接口统一计算返回
const preview = ref<CharacterPreviewStats | null>(null)
let previewSeq = 0

async function refreshPreview() {
  const seq = ++previewSeq
  try {
    const res = await previewCharacterStats({ ...allocation })
    if (seq === previewSeq) {
      preview.value = res
    }
  } catch {
    // 断连时保留上一次有效预览
  }
}

watch(
  () => ({ ...allocation }),
  () => {
    void refreshPreview()
  },
  { deep: true },
)

onMounted(() => {
  void refreshPreview()
})

const totalPoints = computed(() => preview.value?.total_points ?? 60)
const baseAttr = computed(() => preview.value?.base_attr ?? 30)
const remainingPoints = computed(() => preview.value?.remaining_points ?? 0)
const previewHp = computed(() => preview.value?.max_hp ?? null)
const previewMp = computed(() => preview.value?.max_mp ?? null)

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
  const maxAlloc = 100 - baseAttr.value
  const next = allocation[key] + delta
  if (next < 0 || next > maxAlloc) return
  if (delta > 0 && remainingPoints.value < delta) return
  allocation[key] = next
}

function randomize() {
  const maxAlloc = 100 - baseAttr.value
  for (const key of attrKeys) allocation[key] = 0
  let left = totalPoints.value
  while (left > 0) {
    const key = attrKeys[Math.floor(Math.random() * attrKeys.length)]
    const step = Math.min(left, 5)
    if (allocation[key] + step <= maxAlloc) {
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
    errorMsg.value = `自由属性点必须恰好分配 ${totalPoints.value} 点（当前剩余 ${remainingPoints.value} 点）`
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
  <div class="grid gap-5 lg:grid-cols-[1fr_1.18fr]">
    <!-- 左栏：人物档案名册 -->
    <div class="crpg-panel space-y-3.5 p-5">
      <div class="flex items-center justify-between border-b border-[#e0ceb1]/12 pb-3">
        <h3 class="font-serif-rpg text-base font-bold text-[#f0e5d1]">
          人物卡库 ({{ store.characters.length }})
        </h3>
        <button
          type="button"
          class="crpg-btn-ghost inline-flex items-center gap-1.5 px-3 py-1.5 text-xs"
          @click="resetForm"
        >
          <Plus class="h-3.5 w-3.5 text-[#c59f60]" />
          新建人物卡
        </button>
      </div>

      <div v-if="store.characters.length === 0" class="py-10 text-center text-xs text-[#7c7265]">
        还没有人物卡，在右侧创建你的第一位冒险者吧。
      </div>

      <div class="space-y-2.5">
        <div
          v-for="ch in store.characters"
          :key="ch.profile_id"
          class="border p-3.5 transition"
          :class="
            editingId === ch.profile_id
              ? 'border-[#c59f60]/75 bg-[#221b12]'
              : 'border-[#e0ceb1]/10 bg-[#110f0d] hover:border-[#e0ceb1]/22'
          "
        >
          <div class="flex items-start justify-between gap-2">
            <div class="flex items-center gap-2.5">
              <div
                class="flex h-9 w-9 items-center justify-center border border-[#c59f60]/40 bg-[#1c1710] text-[#e5c78e]"
              >
                <User class="h-4 w-4" />
              </div>
              <div>
                <div class="font-serif-rpg text-sm font-bold text-[#f2e7d3]">{{ ch.name }}</div>
                <div class="font-mono-rpg text-[11px] text-[#9a8f80]">
                  HP {{ ch.max_hp }} · MP {{ ch.max_mp }}
                </div>
              </div>
            </div>

            <div class="flex items-center gap-1">
              <button
                type="button"
                title="编辑"
                class="crpg-btn-ghost p-1.5"
                @click="startEdit(ch)"
              >
                <Pencil class="h-3.5 w-3.5" />
              </button>
              <button
                type="button"
                title="删除"
                class="crpg-btn-ghost p-1.5 hover:border-[#c2414b]/60 hover:text-[#f3b6bc]"
                @click="handleDelete(ch)"
              >
                <Trash2 class="h-3.5 w-3.5" />
              </button>
            </div>
          </div>

          <p v-if="ch.bio" class="mt-2 text-xs leading-relaxed text-[#9a8f80]">{{ ch.bio }}</p>

          <div class="font-mono-rpg mt-3 grid grid-cols-3 gap-1.5 text-[11px]">
            <span
              v-for="key in attrKeys"
              :key="key"
              class="border border-[#e0ceb1]/10 bg-[#0b0a08] px-2 py-1 text-[#bfb4a4]"
            >
              {{ ATTR_LABELS[key] }} <strong class="text-[#e5c78e]">{{ ch.attributes[key] }}</strong>
            </span>
          </div>
        </div>
      </div>
    </div>

    <!-- 右栏：新建 / 修订角色表单 -->
    <div class="crpg-panel space-y-4 p-5">
      <div class="flex items-center justify-between border-b border-[#e0ceb1]/12 pb-3">
        <h3 class="font-serif-rpg text-base font-bold text-[#f0e5d1]">
          {{ editingId ? '编辑人物卡' : '创建新人物卡' }}
        </h3>
        <button
          type="button"
          class="crpg-btn-ghost inline-flex items-center gap-1.5 px-3 py-1.5 text-xs"
          @click="randomize"
        >
          <Dices class="h-3.5 w-3.5 text-[#c59f60]" />
          随机分配 60 点
        </button>
      </div>

      <div class="grid gap-3 sm:grid-cols-2">
        <label class="space-y-1.5">
          <span class="text-xs text-[#9a8f80]">角色姓名 *</span>
          <input
            v-model="formName"
            type="text"
            maxlength="24"
            placeholder="例如：黑鸦·林恩"
            class="crpg-input w-full px-3 py-2 text-sm"
          />
        </label>

        <div class="crpg-inset flex flex-col justify-center px-3.5 py-2 font-mono-rpg text-xs">
          <div class="text-[#9a8f80]">
            剩余自由点数：
            <strong :class="remainingPoints === 0 ? 'text-[#76c89f]' : 'text-[#e5c78e]'">
              {{ remainingPoints }} / {{ totalPoints }}
            </strong>
          </div>
          <div class="mt-1 text-[11px] text-[#7c7265]">
            初始 HP <strong class="text-[#e69ca2]">{{ previewHp ?? '--' }}</strong> · MP
            <strong class="text-[#9ec7ec]">{{ previewMp ?? '--' }}</strong>
          </div>
        </div>
      </div>

      <label class="block space-y-1.5">
        <span class="text-xs text-[#9a8f80]">角色简介（选填）</span>
        <input
          v-model="formBio"
          type="text"
          maxlength="200"
          placeholder="一句话描述角色出身或性格..."
          class="crpg-input w-full px-3 py-2 text-sm"
        />
      </label>

      <div class="grid gap-2.5 sm:grid-cols-2">
        <div
          v-for="key in attrKeys"
          :key="key"
          class="crpg-inset flex flex-col justify-between p-3"
        >
          <div class="flex items-center justify-between">
            <div>
              <div class="font-serif-rpg text-xs font-bold text-[#e6dfd1]">
                {{ ATTR_LABELS[key] }}
              </div>
              <div class="font-mono-rpg mt-0.5 text-[11px] text-[#857b6e]">
                {{ baseAttr }} + {{ allocation[key] }} =
                <strong class="text-[#e5c78e]">{{ preview?.attributes[key] ?? '--' }}</strong>
              </div>
            </div>

            <div class="font-mono-rpg flex items-center gap-1 text-xs">
              <button
                type="button"
                class="crpg-btn-ghost h-7 w-7 text-center"
                @click="adjust(key, -5)"
              >
                -5
              </button>
              <button
                type="button"
                class="crpg-btn-ghost h-7 w-7 text-center"
                @click="adjust(key, -1)"
              >
                -1
              </button>
              <button
                type="button"
                class="crpg-btn-ghost h-7 w-7 text-center"
                @click="adjust(key, 1)"
              >
                +1
              </button>
              <button
                type="button"
                class="crpg-btn-ghost h-7 w-7 text-center"
                @click="adjust(key, 5)"
              >
                +5
              </button>
            </div>
          </div>

          <div class="mt-2.5 h-1 w-full overflow-hidden bg-[#1a1714]">
            <div
              class="h-full bg-[#c59f60]/75 transition-all duration-200"
              :style="{ width: `${Math.min(100, preview?.attributes[key] ?? 0)}%` }"
            />
          </div>
        </div>
      </div>

      <div
        v-if="errorMsg"
        class="border border-[#c2414b]/50 bg-[#261215] px-3 py-2 text-xs text-[#f3b6bc]"
      >
        {{ errorMsg }}
      </div>
      <div
        v-if="statusMsg"
        class="border border-[#4e8f6d]/50 bg-[#14241c] px-3 py-2 text-xs text-[#a3dec0]"
      >
        {{ statusMsg }}
      </div>

      <div class="flex justify-end gap-2 border-t border-[#e0ceb1]/12 pt-3">
        <button
          v-if="editingId"
          type="button"
          class="crpg-btn-ghost px-4 py-2 text-xs"
          @click="resetForm"
        >
          取消编辑
        </button>
        <button
          type="button"
          :disabled="saving || remainingPoints !== 0"
          class="crpg-btn-brass px-6 py-2 text-xs disabled:opacity-40"
          @click="handleSave"
        >
          {{ saving ? '保存中...' : editingId ? '保存修改' : '创建人物卡' }}
        </button>
      </div>
    </div>
  </div>
</template>
