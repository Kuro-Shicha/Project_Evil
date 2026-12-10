import Phaser from 'phaser'
import type {
  GameSnapshot,
  NodeSummary,
  NodeType,
  RollDetail,
  StateChange,
} from '../types/game'

export interface TurnFxPayload {
  seq: number
  rolls: RollDetail[]
  stateChanges: StateChange[]
  ruleError?: string
}

interface LayoutNode extends NodeSummary {
  x: number
  y: number
}

const NODE_PALETTE: Record<NodeType, { hex: number; css: string; glyph: string }> = {
  town: { hex: 0x5aa882, css: '#98d8b7', glyph: '营' },
  event: { hex: 0xc59f60, css: '#e7ca94', glyph: '奇' },
  combat: { hex: 0xcf535d, css: '#f3a8ae', glyph: '战' },
}

export class WorldScene extends Phaser.Scene {
  private bgGraphics!: Phaser.GameObjects.Graphics
  private edgeGraphics!: Phaser.GameObjects.Graphics
  private mapLayer!: Phaser.GameObjects.Container
  private enemyLayer!: Phaser.GameObjects.Container
  private fxLayer!: Phaser.GameObjects.Container

  private playerToken: Phaser.GameObjects.Container | null = null
  private ambientEmitter: Phaser.GameObjects.Particles.ParticleEmitter | null = null
  private currentGenre = ''
  private lastSnapshot: GameSnapshot | null = null
  private nodePositions = new Map<string, { x: number; y: number }>()
  private lastPlayerNodeId: string | null = null

  private logicalW = 800
  private logicalH = 260
  private dpr = 2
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
    this.cameras.main.centerOn(this.logicalW / 2, this.logicalH / 2)

    if (this.lastSnapshot) {
      this.renderSnapshot(this.lastSnapshot, true)
    } else {
      this.drawBackground('暗黑奇幻')
    }
  }

  create() {
    this.createParticleTexture()

    this.bgGraphics = this.add.graphics()
    this.edgeGraphics = this.add.graphics()
    this.mapLayer = this.add.container(0, 0)
    this.enemyLayer = this.add.container(0, 0)
    this.fxLayer = this.add.container(0, 0)

    this.cameras.main.setZoom(this.dpr)
    this.cameras.main.centerOn(this.logicalW / 2, this.logicalH / 2)

    if (this.lastSnapshot) {
      this.renderSnapshot(this.lastSnapshot, true)
    } else {
      this.drawBackground('暗黑奇幻')
    }
  }

  private get textRes(): number {
    return Math.max(2, Math.ceil(this.dpr * 1.5))
  }

  private createParticleTexture() {
    if (this.textures.exists('soft_orb')) return
    const g = this.make.graphics({ x: 0, y: 0 })
    g.fillStyle(0xffffff, 0.25)
    g.fillCircle(8, 8, 8)
    g.fillStyle(0xffffff, 0.7)
    g.fillCircle(8, 8, 4.5)
    g.fillStyle(0xffffff, 1)
    g.fillCircle(8, 8, 2)
    g.generateTexture('soft_orb', 16, 16)
    g.destroy()
  }

  private drawBackground(genre: string) {
    const w = this.logicalW
    const h = this.logicalH
    const isCyber = genre.includes('赛博')

    this.bgGraphics.clear()
    this.bgGraphics.fillGradientStyle(
      isCyber ? 0x091019 : 0x0f0d0b,
      isCyber ? 0x0e1624 : 0x15120f,
      isCyber ? 0x080c13 : 0x0b0a08,
      isCyber ? 0x140e20 : 0x140f0e,
      1,
    )
    this.bgGraphics.fillRect(0, 0, w, h)

    // 羊皮星图细微经纬刻度点
    const dotColor = isCyber ? 0x58a6d8 : 0xc59f60
    this.bgGraphics.fillStyle(dotColor, isCyber ? 0.13 : 0.09)
    const step = 32
    for (let x = 20; x < w; x += step) {
      for (let y = 20; y < h; y += step) {
        this.bgGraphics.fillCircle(x, y, 0.9)
      }
    }

    if (this.currentGenre !== genre || !this.ambientEmitter) {
      this.currentGenre = genre
      this.ambientEmitter?.destroy()
      if (isCyber) {
        this.ambientEmitter = this.add.particles(0, 0, 'soft_orb', {
          x: { min: 0, max: w },
          y: -8,
          lifespan: 2400,
          speedY: { min: 80, max: 140 },
          speedX: { min: -20, max: -8 },
          scale: { start: 0.28, end: 0.06 },
          alpha: { start: 0.4, end: 0 },
          tint: [0x38bdf8, 0xa855f7],
          frequency: 130,
        })
      } else {
        this.ambientEmitter = this.add.particles(0, 0, 'soft_orb', {
          x: { min: 0, max: w },
          y: h + 8,
          lifespan: 4200,
          speedY: { min: -26, max: -12 },
          speedX: { min: -10, max: 10 },
          scale: { start: 0.32, end: 0.05 },
          alpha: { start: 0.45, end: 0 },
          tint: [0xd4af63, 0xe05268, 0xfef3c7],
          frequency: 190,
        })
      }
      this.ambientEmitter.setDepth(1)
      this.edgeGraphics.setDepth(2)
      this.mapLayer.setDepth(3)
      this.enemyLayer.setDepth(4)
      this.fxLayer.setDepth(10)
    }
  }

  public renderSnapshot(snapshot: GameSnapshot, immediate = false) {
    this.lastSnapshot = snapshot
    if (!this.sys || !this.sys.isActive()) return

    const genre = snapshot.world_meta?.genre || '暗黑奇幻'
    this.drawBackground(genre)

    const w = this.logicalW
    const h = this.logicalH
    const nodes = snapshot.all_nodes ?? []
    const curNode = snapshot.current_node
    const canMove = snapshot.can_move ?? true
    const neighborIds = new Set((snapshot.neighbors ?? []).map((n) => n.node_id))
    const enemies = snapshot.node_enemies ?? []
    const hasEnemies = enemies.length > 0

    const mapRightBound = hasEnemies ? Math.max(360, w - 220) : w - 68
    const layoutNodes = this.computeLayout(nodes, 68, mapRightBound, 60, h - 48)

    this.nodePositions.clear()
    for (const ln of layoutNodes) {
      this.nodePositions.set(ln.node_id, { x: ln.x, y: ln.y })
    }

    // 1. 双层柔光连线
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

        if (isActiveEdge && canMove) {
          this.edgeGraphics.lineStyle(5, 0xc59f60, 0.16)
          this.edgeGraphics.lineBetween(a.x, a.y, b.x, b.y)
          this.edgeGraphics.lineStyle(1.6, 0xe5c78e, 0.88)
          this.edgeGraphics.lineBetween(a.x, a.y, b.x, b.y)
        } else {
          this.edgeGraphics.lineStyle(1.1, 0x73685b, 0.34)
          this.edgeGraphics.lineBetween(a.x, a.y, b.x, b.y)
        }
      }
    }

    // 2. 超清精绘节点徽章 + 战争迷雾标签
    this.mapLayer.removeAll(true)
    for (const node of layoutNodes) {
      const isCurrent = curNode?.node_id === node.node_id
      const isReachable = neighborIds.has(node.node_id) && canMove
      const isFogged = !node.visited && !isCurrent
      const isBoss = Boolean(node.is_boss_node)
      const palette = NODE_PALETTE[node.node_type] ?? NODE_PALETTE.event
      const visibleAlpha = node.visited || isCurrent ? 1 : isReachable ? 0.9 : 0.34

      const container = this.add.container(node.x, node.y)

      // 可达提示柔光环
      if (isReachable) {
        const glow = this.add.circle(0, 0, isBoss ? 25 : 22, 0xc59f60, 0.14)
        glow.setStrokeStyle(1.2, 0xc59f60, 0.72)
        container.add(glow)
      }

      // 节点造型：事件用旋转菱形，城镇/战斗/终局用双环圆徽章
      const hitRadius = isBoss ? 19 : isCurrent ? 18 : 15
      let hitTarget: Phaser.GameObjects.Shape

      if (node.node_type === 'event' && !isBoss) {
        const size = isCurrent ? 25 : 21
        const diamond = this.add
          .rectangle(0, 0, size, size, 0x171411, 1)
          .setAngle(45)
          .setStrokeStyle(isCurrent ? 2.4 : 1.6, palette.hex, visibleAlpha)
        container.add(diamond)
        hitTarget = diamond
      } else {
        const outer = this.add
          .circle(0, 0, hitRadius, 0x171411, 1)
          .setStrokeStyle(isCurrent || isBoss ? 2.5 : 1.6, palette.hex, visibleAlpha)
        const inner = this.add
          .circle(0, 0, hitRadius - 4, palette.hex, isCurrent ? 0.22 : isFogged ? 0.05 : 0.12)
        container.add([outer, inner])
        hitTarget = outer
      }

      // 战争迷雾：未访问节点显示 "?"（终局节点显示 "终"），访问后显示类型徽字
      const glyphChar = isBoss ? '终' : isFogged ? '?' : palette.glyph
      const glyph = this.add
        .text(0, 0, glyphChar, {
          fontSize: isCurrent || isBoss ? '12px' : '11px',
          fontStyle: 'bold',
          color: isFogged && !isBoss ? '#bfb4a4' : palette.css,
          fontFamily: '"Noto Serif SC", "PingFang SC", "Microsoft YaHei", serif',
          resolution: this.textRes,
        })
        .setOrigin(0.5)
        .setAlpha(visibleAlpha)
      container.add(glyph)

      // 节点名称铭牌（未探索远端迷雾显示 ???，相邻可达迷雾显示占位区号）
      const displayName =
        node.visited || isCurrent
          ? node.node_name
          : isBoss
            ? '终局区域'
            : isReachable
              ? node.node_name
              : '???'

      const labelText = this.add
        .text(0, 29, displayName, {
          fontSize: '11px',
          fontStyle: isCurrent ? 'bold' : 'normal',
          color: isCurrent
            ? '#f3e5c8'
            : isReachable
              ? '#dfd6c7'
              : node.visited
                ? '#a89d8e'
                : '#6e6559',
          fontFamily: '"Noto Serif SC", "PingFang SC", "Microsoft YaHei", serif',
          resolution: this.textRes,
        })
        .setOrigin(0.5)

      const pillW = labelText.width + 14
      const pillBg = this.add
        .rectangle(0, 29, pillW, 18, 0x0d0b09, isCurrent ? 0.94 : isFogged && !isReachable ? 0.55 : 0.82)
        .setStrokeStyle(1, isCurrent ? 0xc59f60 : 0xe0ceb1, isCurrent ? 0.6 : 0.12)
      container.add([pillBg, labelText])

      if (isReachable) {
        hitTarget.setInteractive({ useHandCursor: true })
        hitTarget.on('pointerover', () => {
          this.tweens.add({ targets: container, scale: 1.12, duration: 110 })
        })
        hitTarget.on('pointerout', () => {
          this.tweens.add({ targets: container, scale: 1.0, duration: 110 })
        })
        hitTarget.on('pointerdown', () => {
          this.onNodeClickCallback?.(node.node_id, node.node_name, node.visited)
        })
      }

      this.mapLayer.add(container)
    }

    // 3. 玩家棋子（鎏金呼吸光环）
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
          duration: 380,
          ease: 'Cubic.easeOut',
        })
      }
      this.lastPlayerNodeId = curNode.node_id
    }

    // 4. 战斗节点敌人状态卡片（右侧舞台）
    this.enemyLayer.removeAll(true)
    if (hasEnemies) {
      const panelX = w - 108
      const startY = Math.max(70, h / 2 - ((enemies.length - 1) * 76) / 2)

      enemies.forEach((enemy, idx) => {
        const ey = startY + idx * 82
        const card = this.add.container(panelX, ey)
        const hasEffects = enemy.is_alive && (enemy.status_effects?.length ?? 0) > 0
        const cardH = hasEffects ? 72 : 58

        const bg = this.add
          .rectangle(0, 0, 188, cardH, enemy.is_alive ? 0x1d1213 : 0x13110f, 0.95)
          .setStrokeStyle(1.1, enemy.is_alive ? 0xc2414b : 0x453e37, 0.78)
        card.add(bg)

        const topY = hasEffects ? -21 : -14
        const barY = hasEffects ? -1 : 10

        const nameTxt = this.add
          .text(-82, topY, enemy.is_alive ? enemy.name : `${enemy.name} (阵亡)`, {
            fontSize: '12px',
            fontStyle: 'bold',
            color: enemy.is_alive ? '#f4c7cb' : '#73695e',
            fontFamily: '"Noto Serif SC", "PingFang SC", serif',
            resolution: this.textRes,
          })
          .setOrigin(0, 0.5)
        card.add(nameTxt)

        const hpTxt = this.add
          .text(82, topY, `${enemy.hp}/${enemy.max_hp}`, {
            fontSize: '11px',
            color: '#cfc5b4',
            fontFamily: 'monospace',
            resolution: this.textRes,
          })
          .setOrigin(1, 0.5)
        card.add(hpTxt)

        const barW = 164
        const ratio = Math.max(0, Math.min(1, enemy.hp / Math.max(1, enemy.max_hp)))
        const barBg = this.add.rectangle(0, barY, barW, 7, 0x0a0908)
        const barFill = this.add
          .rectangle(-barW / 2, barY, barW * ratio, 7, enemy.is_alive ? 0xc2414b : 0x453e37)
          .setOrigin(0, 0.5)
        card.add([barBg, barFill])

        if (hasEffects) {
          const effSummary = enemy.status_effects
            .slice(0, 2)
            .map((ef) => `${ef.name}${ef.duration > 0 ? `(${ef.duration}t)` : ''}`)
            .join(' · ')
          const effTxt = this.add
            .text(-82, 20, effSummary, {
              fontSize: '10px',
              color: '#e5c78e',
              fontFamily: '"PingFang SC", "Microsoft YaHei", sans-serif',
              resolution: this.textRes,
            })
            .setOrigin(0, 0.5)
          card.add(effTxt)
        }

        this.enemyLayer.add(card)
      })
    }
  }

  private createPlayerToken(x: number, y: number): Phaser.GameObjects.Container {
    const token = this.add.container(x, y)
    token.setDepth(6)

    const pulse = this.add.circle(0, 0, 22, 0xd4af63, 0.14)
    pulse.setStrokeStyle(1.5, 0xedd399, 0.85)
    this.tweens.add({
      targets: pulse,
      scale: { from: 0.92, to: 1.3 },
      alpha: { from: 0.8, to: 0.12 },
      duration: 1500,
      yoyo: true,
      repeat: -1,
      ease: 'Sine.easeInOut',
    })

    const pointer = this.add
      .rectangle(0, -25, 7, 7, 0xedd399, 1)
      .setAngle(45)
    this.tweens.add({
      targets: pointer,
      y: -30,
      duration: 750,
      yoyo: true,
      repeat: -1,
      ease: 'Sine.easeInOut',
    })

    token.add([pulse, pointer])
    return token
  }

  public playTurnFx(fx: TurnFxPayload) {
    if (!this.sys || !this.sys.isActive()) return

    const w = this.logicalW
    const h = this.logicalH
    const playerPos =
      this.lastPlayerNodeId && this.nodePositions.has(this.lastPlayerNodeId)
        ? this.nodePositions.get(this.lastPlayerNodeId)!
        : { x: w * 0.35, y: h * 0.5 }
    const enemyPos = { x: w - 108, y: h * 0.45 }

    for (const roll of fx.rolls) {
      if (roll.outcome === 'critical_success') {
        this.spawnBurst(playerPos.x, playerPos.y, 0xedd399)
        this.spawnFloatingText(playerPos.x, playerPos.y - 34, '大成功', '#f7e7c0', '16px')
      } else if (roll.outcome === 'critical_failure') {
        this.cameras.main.shake(220, 0.005)
        this.spawnFloatingText(playerPos.x, playerPos.y - 34, '大失败', '#fda4af', '16px')
      }
    }

    let offsetIdx = 0
    for (const ch of fx.stateChanges) {
      if (ch.field === 'hp' && typeof ch.delta === 'number' && ch.delta !== 0) {
        const isEnemy = ch.entity_id !== 'player_1'
        const pos = isEnemy ? enemyPos : playerPos
        const label = ch.delta < 0 ? `${ch.delta} HP` : `+${ch.delta} HP`
        const color = ch.delta < 0 ? '#fda4af' : '#6ee7b7'
        this.spawnFloatingText(pos.x, pos.y - 20 - offsetIdx * 20, label, color, '15px')
        offsetIdx += 1

        if (ch.delta < 0) {
          this.cameras.main.shake(140, 0.003)
          this.spawnBurst(pos.x, pos.y, 0xe05268)
        } else {
          this.spawnBurst(pos.x, pos.y, 0x34c78c)
        }
      }
    }
  }

  private spawnFloatingText(
    x: number,
    y: number,
    text: string,
    color: string,
    fontSize: string,
  ) {
    const txt = this.add
      .text(x, y, text, {
        fontSize,
        fontStyle: 'bold',
        color,
        stroke: '#090a0f',
        strokeThickness: 4,
        fontFamily: '"PingFang SC", "Microsoft YaHei", sans-serif',
        resolution: this.textRes,
      })
      .setOrigin(0.5)
    this.fxLayer.add(txt)

    this.tweens.add({
      targets: txt,
      y: y - 44,
      alpha: 0,
      duration: 1150,
      ease: 'Cubic.easeOut',
      onComplete: () => txt.destroy(),
    })
  }

  private spawnBurst(x: number, y: number, tint: number) {
    const emitter = this.add.particles(x, y, 'soft_orb', {
      speed: { min: 40, max: 120 },
      angle: { min: 0, max: 360 },
      scale: { start: 0.55, end: 0 },
      alpha: { start: 0.9, end: 0 },
      lifespan: 500,
      tint,
      emitting: false,
    })
    emitter.setDepth(12)
    emitter.explode(14)
    this.time.delayedCall(600, () => emitter.destroy())
  }

  private computeLayout(
    nodes: NodeSummary[],
    minX: number,
    maxX: number,
    minY: number,
    maxY: number,
  ): LayoutNode[] {
    if (nodes.length === 0) return []
    const hasExplicitLayers = nodes.some((n) => typeof n.layer === 'number' && n.layer > 0)
    const layers = new Map<number, NodeSummary[]>()

    if (hasExplicitLayers) {
      // 优先使用分层骨架的固定 layer 列坐标，保证地图永不抖动
      for (const n of nodes) {
        const d = n.layer ?? 0
        if (!layers.has(d)) layers.set(d, [])
        layers.get(d)!.push(n)
      }
      for (const list of layers.values()) {
        list.sort((a, b) => a.node_id.localeCompare(b.node_id))
      }
    } else {
      const nodeMap = new Map(nodes.map((n) => [n.node_id, n]))
      const rootId = nodes.find((n) => n.visited)?.node_id ?? nodes[0].node_id

      const depth = new Map<string, number>([[rootId, 0]])
      const queue = [rootId]
      while (queue.length > 0) {
        const cur = queue.shift()!
        const d = depth.get(cur) ?? 0
        for (const nb of nodeMap.get(cur)?.neighbor_nodes ?? []) {
          if (nodeMap.has(nb) && !depth.has(nb)) {
            depth.set(nb, d + 1)
            queue.push(nb)
          }
        }
      }
      for (const n of nodes) {
        if (!depth.has(n.node_id)) depth.set(n.node_id, 0)
      }
      for (const n of nodes) {
        const d = depth.get(n.node_id) ?? 0
        if (!layers.has(d)) layers.set(d, [])
        layers.get(d)!.push(n)
      }
    }

    const maxLayer = Math.max(...layers.keys(), 1)
    const result: LayoutNode[] = []
    for (const [layerIdx, list] of layers.entries()) {
      const x =
        maxLayer === 0
          ? (minX + maxX) / 2
          : minX + (layerIdx / maxLayer) * (maxX - minX)
      list.forEach((n, idx) => {
        const y =
          list.length === 1
            ? (minY + maxY) / 2
            : minY + (idx / (list.length - 1)) * (maxY - minY)
        result.push({ ...n, x, y })
      })
    }
    return result
  }
}
