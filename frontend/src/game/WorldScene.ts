import Phaser from 'phaser'
import type {
  GameSnapshot,
  NodeSummary,
  NodeType,
  RewardHint,
  StateChange,
} from '../types/game'

export interface TurnFxPayload {
  seq: number
  stateChanges: StateChange[]
}

interface LayoutNode extends NodeSummary {
  x: number
  y: number
}

const NODE_PALETTE: Record<NodeType, { hex: number; css: string; glyph: string; label: string }> = {
  town: { hex: 0x4e8f6d, css: '#98d8b7', glyph: '营', label: '营火' },
  shop: { hex: 0x29adff, css: '#7cd0ff', glyph: '商', label: '行商' },
  treasure: { hex: 0xffec27, css: '#ffec27', glyph: '宝', label: '宝箱' },
  event: { hex: 0xc8a05a, css: '#ebcd91', glyph: '奇', label: '奇遇' },
  combat: { hex: 0xc2414b, css: '#f2a6ac', glyph: '战', label: '战斗' },
}

const REWARD_LABELS: Record<RewardHint, string> = {
  none: '',
  rest: '休整',
  supply: '补给',
  loot: '战利品',
  rare_loot: '稀有',
}

const UI_FONT_MONO = '"JetBrains Mono", "Cascadia Mono", "Consolas", monospace'
const UI_FONT_SANS = '"PingFang SC", "Microsoft YaHei", system-ui, sans-serif'

const COL_SPACING = 176
const ROW_SPACING = 88
const PAD_X = 96
const PAD_Y = 58

export class WorldScene extends Phaser.Scene {
  private bgGraphics!: Phaser.GameObjects.Graphics
  private edgeGraphics!: Phaser.GameObjects.Graphics
  private mapLayer!: Phaser.GameObjects.Container
  private fxLayer!: Phaser.GameObjects.Container

  private playerToken: Phaser.GameObjects.Container | null = null
  private lastSnapshot: GameSnapshot | null = null
  private nodePositions = new Map<string, { x: number; y: number }>()
  private lastPlayerNodeId: string | null = null

  private logicalW = 800
  private logicalH = 320
  private worldW = 800
  private worldH = 320
  private dpr = 2

  private isDragging = false
  private dragMoved = false
  private dragStartX = 0
  private dragStartY = 0
  private camStartX = 0
  private camStartY = 0

  private onNodeClickCallback: ((nodeId: string, nodeName: string, visited: boolean) => void) | null = null

  constructor() {
    super({ key: 'WorldScene' })
  }

  public setNodeClickHandler(cb: (nodeId: string, nodeName: string, visited: boolean) => void) {
    this.onNodeClickCallback = cb
  }

  public setViewport(logicalW: number, logicalH: number, dpr: number) {
    this.logicalW = Math.max(320, logicalW)
    this.logicalH = Math.max(180, logicalH)
    this.dpr = Math.max(1, dpr)
    if (!this.sys || !this.sys.isActive()) return

    this.cameras.main.setZoom(this.dpr)
    if (this.lastSnapshot) {
      this.renderSnapshot(this.lastSnapshot, true)
    } else {
      this.drawBackground(this.logicalW, this.logicalH, 0)
    }
  }

  private get scrollOriginOffsetX(): number {
    return (-this.logicalW * (this.dpr - 1)) / 2
  }

  private get scrollOriginOffsetY(): number {
    return (-this.logicalH * (this.dpr - 1)) / 2
  }

  private getLayerX(layerIdx: number, maxLayer: number): number {
    const neededW = PAD_X * 2 + maxLayer * COL_SPACING
    if (neededW <= this.logicalW && maxLayer > 0) {
      return PAD_X + (layerIdx / maxLayer) * (this.logicalW - PAD_X * 2)
    }
    return PAD_X + layerIdx * COL_SPACING
  }

  public focusCurrentNode(immediate = false) {
    if (!this.sys || !this.sys.isActive()) return
    const curId = this.lastSnapshot?.current_node?.node_id
    if (!curId || !this.nodePositions.has(curId)) return
    const pos = this.nodePositions.get(curId)!
    // 略微向右偏移，把前方 2~3 层待选路线完整留在视野内
    const desiredCenterX = pos.x + Math.min(180, this.logicalW * 0.22)
    const desiredCenterY = pos.y
    const targetScrollX = this.clampScrollX(desiredCenterX - (this.logicalW * this.dpr) / 2)
    const targetScrollY = this.clampScrollY(desiredCenterY - (this.logicalH * this.dpr) / 2)

    if (immediate) {
      this.cameras.main.setScroll(targetScrollX, targetScrollY)
    } else {
      this.tweens.add({
        targets: this.cameras.main,
        scrollX: targetScrollX,
        scrollY: targetScrollY,
        duration: 320,
        ease: 'Cubic.easeOut',
      })
    }
  }

  create() {
    this.bgGraphics = this.add.graphics().setDepth(0)
    this.edgeGraphics = this.add.graphics().setDepth(2)
    this.mapLayer = this.add.container(0, 0).setDepth(3)
    this.fxLayer = this.add.container(0, 0).setDepth(10)

    this.cameras.main.setZoom(this.dpr)
    this.bindCameraControls()

    if (this.lastSnapshot) {
      this.renderSnapshot(this.lastSnapshot, true)
    } else {
      this.drawBackground(this.logicalW, this.logicalH, 0)
    }
  }

  private bindCameraControls() {
    this.input.on('pointerdown', (pointer: Phaser.Input.Pointer) => {
      // 每次交互前刷新 canvasBounds，避免页面布局变动导致点击坐标偏移
      this.scale.updateBounds()
      this.isDragging = true
      this.dragMoved = false
      this.dragStartX = pointer.x
      this.dragStartY = pointer.y
      this.camStartX = this.cameras.main.scrollX
      this.camStartY = this.cameras.main.scrollY
    })

    this.input.on('pointermove', (pointer: Phaser.Input.Pointer) => {
      if (!this.isDragging || !pointer.isDown) return
      const dx = (pointer.x - this.dragStartX) / this.dpr
      const dy = (pointer.y - this.dragStartY) / this.dpr
      if (Math.abs(dx) > 6 || Math.abs(dy) > 6) {
        this.dragMoved = true
      }
      if (this.dragMoved) {
        this.cameras.main.scrollX = this.clampScrollX(this.camStartX - dx)
        this.cameras.main.scrollY = this.clampScrollY(this.camStartY - dy)
      }
    })

    this.input.on('pointerup', () => {
      this.isDragging = false
    })

    this.input.on(
      'wheel',
      (_pointer: Phaser.Input.Pointer, _objs: unknown, deltaX: number, deltaY: number) => {
        const delta = Math.abs(deltaX) > Math.abs(deltaY) ? deltaX : deltaY
        this.cameras.main.scrollX = this.clampScrollX(this.cameras.main.scrollX + delta * 0.65)
      },
    )
  }

  private clampScrollX(val: number): number {
    const minScroll = this.scrollOriginOffsetX
    const maxScroll = minScroll + Math.max(0, this.worldW - this.logicalW)
    return Math.max(minScroll, Math.min(maxScroll, val))
  }

  private clampScrollY(val: number): number {
    const minScroll = this.scrollOriginOffsetY
    const maxScroll = minScroll + Math.max(0, this.worldH - this.logicalH)
    return Math.max(minScroll, Math.min(maxScroll, val))
  }

  private get textRes(): number {
    return Math.max(2, Math.ceil(this.dpr * 1.5))
  }

  private drawBackground(w: number, h: number, maxLayer: number) {
    this.bgGraphics.clear()
    this.bgGraphics.fillStyle(0x0b0a09, 1)
    this.bgGraphics.fillRect(0, 0, w, h)

    // 每层 1px 淡竖线标尺，与实际节点 X 坐标严格对齐
    if (maxLayer > 0) {
      this.bgGraphics.lineStyle(1, 0xe2ceae, 0.06)
      for (let i = 0; i <= maxLayer; i += 1) {
        const lx = this.getLayerX(i, maxLayer)
        this.bgGraphics.lineBetween(lx, 24, lx, h - 24)
      }
    }
  }

  private buildSubTag(node: NodeSummary): string {
    const parts: string[] = []
    if (node.is_boss_node || node.risk_level === 'boss') {
      parts.push('首领')
    } else if (node.risk_level === 'elite' || node.special_tag === 'elite') {
      parts.push('精英')
    }
    const reward = node.reward_hint ? REWARD_LABELS[node.reward_hint] : ''
    if (reward) parts.push(reward)
    if (typeof node.supply_cost === 'number' && node.supply_cost > 0) {
      parts.push(`-${node.supply_cost}粮`)
    }
    return parts.join(' · ')
  }

  public renderSnapshot(snapshot: GameSnapshot, immediate = false) {
    this.lastSnapshot = snapshot
    if (!this.sys || !this.sys.isActive()) return

    const nodes = snapshot.all_nodes ?? []
    const curNode = snapshot.current_node
    const curLayer = curNode?.layer ?? 0
    const canMove = snapshot.can_move ?? true
    const neighborIds = new Set((snapshot.neighbors ?? []).map((n) => n.node_id))

    const { layoutNodes, worldW, worldH, maxLayer } = this.computeScrollableLayout(nodes)
    this.worldW = worldW
    this.worldH = worldH
    this.cameras.main.setBounds(0, 0, worldW, worldH)
    this.drawBackground(worldW, worldH, maxLayer)

    this.nodePositions.clear()
    for (const ln of layoutNodes) {
      this.nodePositions.set(ln.node_id, { x: ln.x, y: ln.y })
    }

    // 1. 路线连边（当前可达路线用黄铜高亮，已探索路径半亮，其余 1px 细线）
    this.edgeGraphics.clear()
    const drawn = new Set<string>()
    const layoutMap = new Map(layoutNodes.map((n) => [n.node_id, n]))

    for (const a of layoutNodes) {
      for (const nbId of a.neighbor_nodes) {
        const b = layoutMap.get(nbId)
        if (!b) continue
        const key = [a.node_id, b.node_id].sort().join('--')
        if (drawn.has(key)) continue
        drawn.add(key)

        const isActiveEdge =
          curNode &&
          ((a.node_id === curNode.node_id && neighborIds.has(b.node_id)) ||
            (b.node_id === curNode.node_id && neighborIds.has(a.node_id)))
        const bothVisited = a.visited && b.visited

        if (isActiveEdge && canMove) {
          this.edgeGraphics.lineStyle(2.5, 0xc8a05a, 0.95)
        } else if (bothVisited) {
          this.edgeGraphics.lineStyle(1.5, 0xe2ceae, 0.35)
        } else {
          this.edgeGraphics.lineStyle(1, 0xe2ceae, 0.14)
        }
        this.edgeGraphics.lineBetween(a.x, a.y, b.x, b.y)
      }
    }

    // 2. 节点渲染（逐步揭示当前层 + 前方 2 层的类型、风险、奖励与补给消耗）
    this.mapLayer.removeAll(true)

    // 顶部层级刻度（L1, L2... 与节点 X 坐标严格对齐）
    for (let i = 0; i <= maxLayer; i += 1) {
      const lx = this.getLayerX(i, maxLayer)
      const layerLabel = this.add
        .text(lx, 18, i === maxLayer ? '终局' : `L${i + 1}`, {
          fontSize: '10px',
          color: i === curLayer ? '#ebcd91' : '#635a4f',
          fontFamily: UI_FONT_MONO,
          resolution: this.textRes,
        })
        .setOrigin(0.5)
      this.mapLayer.add(layerLabel)
    }

    for (const node of layoutNodes) {
      const isCurrent = curNode?.node_id === node.node_id
      const isLocked = Boolean(node.is_locked)
      const isReachable = neighborIds.has(node.node_id) && canMove && !isLocked
      const isLockedNeighbor = neighborIds.has(node.node_id) && isLocked
      const isBoss = Boolean(node.is_boss_node)
      const isElite = node.risk_level === 'elite' || node.special_tag === 'elite'
      const nodeLayer = node.layer ?? 0
      // 杀戮尖塔 / 集成战略式全图明牌路线预览：所有层的节点类型与风险一目了然，方便全局规划路线
      const isScouted = true
      const isPastLayer = nodeLayer < curLayer && !isCurrent && !isReachable

      const palette = NODE_PALETTE[node.node_type] ?? NODE_PALETTE.event
      const accentHex = isLocked ? 0x8d8273 : isBoss || isElite ? 0xe35d67 : palette.hex
      const accentCss = isLocked ? '#b8a995' : isBoss || isElite ? '#f2a6ac' : palette.css
      const nodeAlpha = isCurrent || isReachable ? 1 : isPastLayer ? 0.38 : isLockedNeighbor ? 0.85 : 0.82

      const container = this.add.container(node.x, node.y)

      // 可达节点外框（清晰引导下一步选择）
      if (isReachable) {
        const ring = this.add
          .rectangle(0, 0, isBoss ? 44 : 38, isBoss ? 44 : 38, 0x0b0a09, 0)
          .setStrokeStyle(1.5, 0xc8a05a, 0.95)
        container.add(ring)
      }

      const size = isBoss ? 34 : isCurrent ? 32 : 28
      const strokeColor = isCurrent ? 0xebcd91 : isLocked ? 0x8d8273 : isScouted ? accentHex : 0x5c5247
      const fillBg = isCurrent ? 0x241d12 : isElite || isBoss ? 0x1c1012 : 0x12110f

      const box = this.add
        .rectangle(0, 0, size, size, fillBg, 1)
        .setStrokeStyle(isCurrent || isBoss ? 2 : 1.5, strokeColor, nodeAlpha)
      container.add(box)

      // 节点类型单字标识（上锁节点显示“锁”）
      const glyphChar = isLocked ? '锁' : isBoss ? '终' : !isScouted ? '?' : isElite ? '精' : palette.glyph
      const glyph = this.add
        .text(0, 0, glyphChar, {
          fontSize: '12px',
          fontStyle: 'bold',
          color: isScouted ? accentCss : '#73695d',
          fontFamily: UI_FONT_SANS,
          resolution: this.textRes,
        })
        .setOrigin(0.5)
        .setAlpha(nodeAlpha)
      container.add(glyph)

      // 节点主标题
      const displayName =
        node.visited || isCurrent || isReachable || isLockedNeighbor
          ? node.node_name
          : isBoss
            ? '终局首领'
            : isScouted
              ? isElite
                ? '精英险地'
                : palette.label
              : '未探测'

      const nameText = this.add
        .text(0, 24, displayName, {
          fontSize: '11px',
          fontStyle: isCurrent ? 'bold' : 'normal',
          color: isCurrent ? '#ebcd91' : isReachable ? '#f2e7d3' : '#cfc5b4',
          fontFamily: UI_FONT_SANS,
          resolution: this.textRes,
        })
        .setOrigin(0.5)
        .setAlpha(nodeAlpha)
      container.add(nameText)

      // 路线取舍副标签（风险 / 奖励倾向 / 补给消耗 / 上锁钥匙提示 / 回头路消耗）
      if (isLocked && isScouted && !isCurrent) {
        const lockLabel = node.required_key ? `需:${node.required_key}` : '已上锁'
        const lockText = this.add
          .text(0, 38, lockLabel, {
            fontSize: '9.5px',
            color: '#ffec27',
            fontFamily: UI_FONT_MONO,
            resolution: this.textRes,
          })
          .setOrigin(0.5)
          .setAlpha(0.9)
        container.add(lockText)
      } else if (isScouted && !node.visited && !isCurrent) {
        const subTag = this.buildSubTag(node)
        if (subTag) {
          const subText = this.add
            .text(0, 38, subTag, {
              fontSize: '9.5px',
              color: isElite || isBoss ? '#e35d67' : '#8d8273',
              fontFamily: UI_FONT_MONO,
              resolution: this.textRes,
            })
            .setOrigin(0.5)
            .setAlpha(isReachable ? 0.95 : 0.72)
          container.add(subText)
        }
      } else if (node.visited && isReachable && !isCurrent && (node.supply_cost ?? 0) > 0) {
        const backtrackText = this.add
          .text(0, 38, '已探索 · -1粮', {
            fontSize: '9.5px',
            color: '#8d8273',
            fontFamily: UI_FONT_MONO,
            resolution: this.textRes,
          })
          .setOrigin(0.5)
          .setAlpha(0.85)
        container.add(backtrackText)
      }

      if (isReachable) {
        box.setInteractive({ useHandCursor: true })
        box.on('pointerover', () => {
          box.setStrokeStyle(2, 0xebcd91, 1)
        })
        box.on('pointerout', () => {
          box.setStrokeStyle(isBoss ? 2 : 1.5, strokeColor, nodeAlpha)
        })
        box.on('pointerup', () => {
          if (this.dragMoved) return
          this.onNodeClickCallback?.(node.node_id, node.node_name, node.visited)
        })
      }

      this.mapLayer.add(container)
    }

    // 3. 玩家位置标记
    if (curNode && this.nodePositions.has(curNode.node_id)) {
      const targetPos = this.nodePositions.get(curNode.node_id)!
      if (!this.playerToken) {
        this.playerToken = this.createPlayerToken(targetPos.x, targetPos.y)
      } else if (immediate || this.lastPlayerNodeId === curNode.node_id) {
        this.playerToken.setPosition(targetPos.x, targetPos.y)
      } else {
        this.tweens.add({
          targets: this.playerToken,
          x: targetPos.x,
          y: targetPos.y,
          duration: 320,
          ease: 'Cubic.easeOut',
        })
      }
      const moved = this.lastPlayerNodeId !== curNode.node_id
      this.lastPlayerNodeId = curNode.node_id
      if (immediate || moved) {
        this.focusCurrentNode(immediate)
      }
    }
  }

  private createPlayerToken(x: number, y: number): Phaser.GameObjects.Container {
    const token = this.add.container(x, y).setDepth(6)
    const marker = this.add.triangle(0, -24, 0, 7, -5, -2, 5, -2, 0xebcd91, 1)
    token.add(marker)
    return token
  }

  public playTurnFx(fx: TurnFxPayload) {
    if (!this.sys || !this.sys.isActive()) return
    // 若本回合包含节点移动，优先在目标节点位置弹出飘字（避免 SSE 中 turn_result 早于 snapshot 导致飘在旧节点）
    let targetNodeId = this.lastPlayerNodeId
    const moveChange = fx.stateChanges.find((ch) => ch.field === 'current_node' && ch.after)
    if (moveChange && this.lastSnapshot) {
      const afterVal = String(moveChange.after)
      const matched = this.lastSnapshot.all_nodes?.find(
        (n) => n.node_id === afterVal || n.node_name === afterVal,
      )
      if (matched) targetNodeId = matched.node_id
    }
    const playerPos =
      targetNodeId && this.nodePositions.has(targetNodeId)
        ? this.nodePositions.get(targetNodeId)!
        : { x: this.logicalW * 0.5, y: this.logicalH * 0.5 }

    let offsetIdx = 0
    for (const ch of fx.stateChanges) {
      if (ch.entity_id !== 'player_1' || typeof ch.delta !== 'number' || ch.delta === 0) continue
      if (ch.field === 'hp' || ch.field === 'supplies' || ch.field === 'stress') {
        const unit = ch.field === 'hp' ? 'HP' : ch.field === 'supplies' ? '补给' : '压力'
        const sign = ch.delta > 0 ? '+' : ''
        const isBad = ch.field === 'stress' ? ch.delta > 0 : ch.delta < 0
        const color = isBad ? '#e35d67' : '#98d8b7'
        this.spawnFloatingText(
          playerPos.x,
          playerPos.y - 26 - offsetIdx * 18,
          `${sign}${ch.delta} ${unit}`,
          color,
        )
        offsetIdx += 1
      }
    }
  }

  private spawnFloatingText(x: number, y: number, text: string, color: string) {
    const txt = this.add
      .text(x, y, text, {
        fontSize: '12px',
        fontStyle: 'bold',
        color,
        fontFamily: UI_FONT_MONO,
        resolution: this.textRes,
      })
      .setOrigin(0.5)
    this.fxLayer.add(txt)

    this.tweens.add({
      targets: txt,
      y: y - 32,
      alpha: 0,
      duration: 950,
      ease: 'Cubic.easeOut',
      onComplete: () => txt.destroy(),
    })
  }

  private computeScrollableLayout(nodes: NodeSummary[]): {
    layoutNodes: LayoutNode[]
    worldW: number
    worldH: number
    maxLayer: number
  } {
    if (nodes.length === 0) {
      return { layoutNodes: [], worldW: this.logicalW, worldH: this.logicalH, maxLayer: 0 }
    }

    const layers = new Map<number, NodeSummary[]>()
    for (const n of nodes) {
      const d = n.layer ?? 0
      if (!layers.has(d)) layers.set(d, [])
      layers.get(d)!.push(n)
    }
    for (const list of layers.values()) {
      list.sort((a, b) => a.node_id.localeCompare(b.node_id))
    }

    const maxLayer = Math.max(...layers.keys(), 0)
    const maxNodesInLayer = Math.max(...Array.from(layers.values()).map((l) => l.length), 1)

    const neededW = PAD_X * 2 + maxLayer * COL_SPACING
    const neededH = PAD_Y * 2 + Math.max(0, maxNodesInLayer - 1) * ROW_SPACING + 24

    const worldW = Math.max(this.logicalW, neededW)
    const worldH = Math.max(this.logicalH, neededH)
    const centerY = worldH / 2

    const result: LayoutNode[] = []
    for (const [layerIdx, list] of layers.entries()) {
      const x = this.getLayerX(layerIdx, maxLayer)

      const span = Math.max(ROW_SPACING, Math.min(115, (worldH - PAD_Y * 2) / Math.max(1, list.length - 1)))
      const totalH = (list.length - 1) * (list.length > 1 ? span : 0)
      const startY = centerY - totalH / 2 - 8

      list.forEach((n, idx) => {
        const y = list.length === 1 ? centerY - 8 : startY + idx * span
        result.push({ ...n, x, y })
      })
    }

    return { layoutNodes: result, worldW, worldH, maxLayer }
  }
}
