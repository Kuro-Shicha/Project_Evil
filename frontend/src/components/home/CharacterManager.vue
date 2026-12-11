<script setup lang="ts">
import { Dices, Pencil, Plus, Trash2, User } from 'lucide-vue-next'
import { computed, onMounted, reactive, ref, watch } from 'vue'
import { previewCharacterStats, type CharacterPreviewStats } from '../../api/client'
import { useGameStore } from '../../stores/gameStore'
import { ATTR_LABELS, type AttrKey, type CharacterProfile } from '../../types/game'
import { ATTR_KEYS as attrKeys } from '../../utils/gameFormat'

const store = useGameStore()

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
  <div class="grid gap-8 lg:grid-cols-[1fr_1.18fr] lg:divide-x-2 lg:divide-[#1a1c2c]/20">
    <!-- 左栏：人物卡列表 -->
    <div class="space-y-3">
      <div class="flex items-center justify-between border-b-2 border-[#1a1c2c] pb-3">
        <h3 class="font-serif-rpg text-base font-bold text-[#1a1c2c]">
          人物卡 ({{ store.characters.length }})
        </h3>
        <button
          type="button"
          class="crpg-btn-ghost inline-flex items-center gap-1.5 px-3 py-1.5 text-xs"
          @click="resetForm"
        >
          <Plus class="h-3.5 w-3.5" />
          新建
        </button>
      </div>

      <div v-if="store.characters.length === 0" class="py-10 text-center text-xs text-[#1a1c2c]/45">
        暂无人物卡
      </div>

      <div class="divide-y-2 divide-[#1a1c2c]/20">
        <div
          v-for="ch in store.characters"
          :key="ch.profile_id"
          class="border-l-4 py-3.5 pl-3.5 pr-1"
          :class="
            editingId === ch.profile_id
              ? 'border-l-[#ff004d] bg-white'
              : 'border-l-transparent hover:bg-[#ffec27]/40'
          "
        >
          <div class="flex items-start justify-between gap-2">
            <div class="flex items-center gap-2.5">
              <User class="h-4 w-4 shrink-0 text-[#ff004d]" />
              <div>
                <div class="font-serif-rpg text-sm font-bold text-[#1a1c2c]">{{ ch.name }}</div>
                <div class="font-mono-rpg text-[11px] text-[#1a1c2c]/60">
                  HP {{ ch.max_hp }} · MP {{ ch.max_mp }}
                </div>
              </div>
            </div>

            <div class="flex items-center gap-2">
              <button
                type="button"
                title="编辑"
                class="border-2 border-[#1a1c2c] bg-white p-1.5 text-[#1a1c2c] shadow-[2px_2px_0_#1a1c2c] hover:bg-[#29adff] hover:text-white active:translate-x-[2px] active:translate-y-[2px] active:shadow-none"
                @click="startEdit(ch)"
              >
                <Pencil class="h-3.5 w-3.5" />
              </button>
              <button
                type="button"
                title="删除"
                class="border-2 border-[#1a1c2c] bg-white p-1.5 text-[#1a1c2c] shadow-[2px_2px_0_#1a1c2c] hover:bg-[#ff004d] hover:text-white active:translate-x-[2px] active:translate-y-[2px] active:shadow-none"
                @click="handleDelete(ch)"
              >
                <Trash2 class="h-3.5 w-3.5" />
              </button>
            </div>
          </div>

          <p v-if="ch.bio" class="mt-2 text-xs leading-relaxed text-[#1a1c2c]/60">{{ ch.bio }}</p>

          <div class="font-mono-rpg mt-2.5 flex flex-wrap gap-x-3 gap-y-1 text-[11px] text-[#1a1c2c]/60">
            <span v-for="key in attrKeys" :key="key">
              {{ ATTR_LABELS[key] }} <strong class="text-[#ff004d]">{{ ch.attributes[key] }}</strong>
            </span>
          </div>
        </div>
      </div>
    </div>

    <!-- 右栏：新建 / 编辑表单 -->
    <div class="space-y-4 lg:pl-8">
      <div class="flex items-center justify-between border-b-2 border-[#1a1c2c] pb-3">
        <h3 class="font-serif-rpg text-base font-bold text-[#1a1c2c]">
          {{ editingId ? '编辑人物卡' : '新建人物卡' }}
        </h3>
        <button
          type="button"
          class="crpg-btn-ghost inline-flex items-center gap-1.5 px-3 py-1.5 text-xs"
          @click="randomize"
        >
          <Dices class="h-3.5 w-3.5" />
          随机分配
        </button>
      </div>

      <div class="grid gap-4 sm:grid-cols-2">
        <label class="space-y-1.5">
          <span class="text-xs text-[#1a1c2c]/60">角色姓名 *</span>
          <input
            v-model="formName"
            type="text"
            maxlength="24"
            placeholder="例如：黑鸦·林恩"
            class="crpg-input w-full px-3 py-2 text-sm"
          />
        </label>

        <div class="flex flex-col justify-end border-b-2 border-[#1a1c2c] pb-2 font-mono-rpg text-xs">
          <div class="text-[#1a1c2c]/60">
            剩余点数：
            <strong :class="remainingPoints === 0 ? 'bg-[#00e436] px-1 text-[#1a1c2c]' : 'text-[#ff004d]'">
              {{ remainingPoints }} / {{ totalPoints }}
            </strong>
          </div>
          <div class="mt-1 text-[11px] text-[#1a1c2c]/60">
            HP <strong class="text-[#ff004d]">{{ previewHp ?? '--' }}</strong> · MP
            <strong class="bg-[#29adff] px-1 text-white">{{ previewMp ?? '--' }}</strong>
          </div>
        </div>
      </div>

      <label class="block space-y-1.5">
        <span class="text-xs text-[#1a1c2c]/60">角色简介（选填）</span>
        <input
          v-model="formBio"
          type="text"
          maxlength="200"
          placeholder="一句话描述角色出身或性格"
          class="crpg-input w-full px-3 py-2 text-sm"
        />
      </label>

      <div class="grid gap-x-6 gap-y-3 border-t-2 border-[#1a1c2c]/20 pt-3 sm:grid-cols-2">
        <div
          v-for="key in attrKeys"
          :key="key"
          class="flex flex-col justify-between pb-2"
        >
          <div class="flex items-center justify-between">
            <div>
              <div class="font-serif-rpg text-xs font-bold text-[#1a1c2c]">
                {{ ATTR_LABELS[key] }}
              </div>
              <div class="font-mono-rpg mt-0.5 text-[11px] text-[#1a1c2c]/60">
                {{ baseAttr }} + {{ allocation[key] }} =
                <strong class="text-[#ff004d]">{{ preview?.attributes[key] ?? '--' }}</strong>
              </div>
            </div>

            <div class="font-mono-rpg flex items-center gap-2 text-xs">
              <button
                type="button"
                class="h-7 w-7 border-2 border-[#1a1c2c] bg-white text-center text-[#1a1c2c] shadow-[2px_2px_0_#1a1c2c] hover:bg-[#29adff] hover:text-white active:translate-x-[2px] active:translate-y-[2px] active:shadow-none"
                @click="adjust(key, -5)"
              >
                -5
              </button>
              <button
                type="button"
                class="h-7 w-7 border-2 border-[#1a1c2c] bg-white text-center text-[#1a1c2c] shadow-[2px_2px_0_#1a1c2c] hover:bg-[#29adff] hover:text-white active:translate-x-[2px] active:translate-y-[2px] active:shadow-none"
                @click="adjust(key, -1)"
              >
                -1
              </button>
              <button
                type="button"
                class="h-7 w-7 border-2 border-[#1a1c2c] bg-white text-center text-[#1a1c2c] shadow-[2px_2px_0_#1a1c2c] hover:bg-[#29adff] hover:text-white active:translate-x-[2px] active:translate-y-[2px] active:shadow-none"
                @click="adjust(key, 1)"
              >
                +1
              </button>
              <button
                type="button"
                class="h-7 w-7 border-2 border-[#1a1c2c] bg-white text-center text-[#1a1c2c] shadow-[2px_2px_0_#1a1c2c] hover:bg-[#29adff] hover:text-white active:translate-x-[2px] active:translate-y-[2px] active:shadow-none"
                @click="adjust(key, 5)"
              >
                +5
              </button>
            </div>
          </div>

          <div class="rpg-bar-track mt-2 h-2 w-full">
            <div
              class="h-full bg-[#ff004d]"
              :style="{ width: `${Math.min(100, preview?.attributes[key] ?? 0)}%` }"
            />
          </div>
        </div>
      </div>

      <div
        v-if="errorMsg"
        class="border-4 border-[#ff004d] bg-white px-3 py-2 text-xs font-bold text-[#ff004d]"
      >
        {{ errorMsg }}
      </div>
      <div
        v-if="statusMsg"
        class="border-4 border-[#00e436] bg-white px-3 py-2 text-xs font-bold text-[#1a1c2c]"
      >
        {{ statusMsg }}
      </div>

      <div class="flex justify-end gap-3 border-t-2 border-[#1a1c2c] pt-3">
        <button
          v-if="editingId"
          type="button"
          class="crpg-btn-ghost px-4 py-2 text-xs"
          @click="resetForm"
        >
          取消
        </button>
        <button
          type="button"
          :disabled="saving || remainingPoints !== 0"
          class="crpg-btn-brass px-6 py-2 text-xs disabled:opacity-40"
          @click="handleSave"
        >
          {{ saving ? '保存中...' : editingId ? '保存修改' : '保存人物卡' }}
        </button>
      </div>
    </div>
  </div>
</template>
