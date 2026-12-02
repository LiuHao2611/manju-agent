<template>
  <div class="sd-rigger">
    <!-- 顶栏 -->
    <div class="sd-rg-head">
      <span class="sd-rg-title">🔧 角色拼装器（§8 部件工程 · 自由拼装=通用部位库组合）</span>
      <div class="sd-rg-mode">
        <button :class="{ on: mode === 'free' }" @click="setMode('free')">🎨 自由拼装</button>
        <button :class="{ on: mode === 'role' }" @click="setMode('role')">🕺 角色拼装</button>
        <button :class="{ on: mode === 'scene' }" @click="setMode('scene')">🏞 场景工程</button>
      </div>
      <span class="sd-rg-note">自由拼装：13 槽位 × 67 通用部位 → 独立角色 · 纯手搓零模型</span>
    </div>

    <!-- ============ 自由拼装模式（通用部位库） ============ -->
    <!-- ============ 自由拼装模式（通用部位库 · Spine 式工具布局） ============ -->
    <div v-if="mode === 'free'" class="sd-rg-layout sd-rg-free">
      <!-- 顶部工具条（一行极简） -->
      <div class="sd-rg-toolbar">
        <button class="sd-rg-tb-btn" :class="{ on: !boneOn }" @click="toggleBone()">自由</button>
        <button class="sd-rg-tb-btn" :class="{ on: boneOn }" @click="toggleBone()">骨骼</button>
        <span class="sd-rg-tb-sep"></span>
        <button class="sd-rg-tb-btn" @click="headPicker = true">🎭 头部</button>
        <select v-model="presetKey" class="sd-rg-tb-sel" @change="loadPreset(presetKey)">
          <option v-for="p in PRESETS" :key="p.key" :value="p.key">{{ p.icon }} {{ p.name }}</option>
        </select>
        <button class="sd-rg-tb-btn" @click="randomFree" title="随机">🎲</button>
        <button class="sd-rg-tb-btn" @click="clearFree" title="清空">🗑</button>
        <span class="sd-rg-tb-sep"></span>
        <select v-model="action.name" class="sd-rg-tb-sel" @change="loadToDesigner(action)">
          <option v-for="a in (boneOn ? BONE_ACTIONS : ACTIONS)" :key="a.name" :value="a.name">{{ a.icon }} {{ a.name }}</option>
        </select>
        <button class="sd-rg-tb-btn" :class="{ on: designerOn }" @click="designerOn = !designerOn">🎞 设计</button>
        <span class="sd-rg-tb-sep"></span>
        <span class="sd-rg-tb-lbl">表情</span>
        <button v-for="f in (boneOn ? BONE_FACE_LIST : MOUTH_STATES)" :key="f.k || f.v" class="sd-rg-tb-btn sd-rg-tb-face"
                :class="{ on: boneOn ? boneFace === f.k : mouthState === f.v }"
                @click="boneOn ? setBoneFace(f.k) : setMouth(f.v)">{{ f.icon }}</button>
        <span style="flex:1"></span>
        <button class="sd-rg-tb-btn primary" @click="saveFreeRig">💾 保存角色</button>
        <button class="sd-rg-tb-btn" @click="copyFreeRef" title="复制引用">📋</button>
      </div>

      <!-- 主画布区（占满剩余） -->
      <div class="sd-rg-main">
        <div class="sd-rg-stage" ref="freeStageEl">
          <div v-if="!boneOn && !freeCount" class="sd-rg-stage-empty">从上方选骨架 · 或下方槽位点选部位</div>
          <template v-if="boneOn">
            <div class="sd-rg-dual">
              <div class="sd-rg-dual-box">
                <div class="sd-rg-dual-t">人物</div>
                <canvas ref="boneCanvasEl" width="512" height="640" class="sd-rg-bone-canvas"></canvas>
              </div>
              <div class="sd-rg-dual-box">
                <div class="sd-rg-dual-t">骨骼</div>
                <canvas ref="boneViewEl" width="512" height="640" class="sd-rg-bone-canvas sd-rg-boneview"></canvas>
              </div>
            </div>
          </template>
          <template v-else>
            <template v-for="slot in PART_LAYER_ORDER" :key="slot">
              <img v-if="freeParts[slot]" :src="freeParts[slot]" class="sd-rg-layer"
                   :class="{ 'sd-rg-layer-drag': designerOn && activeParts.includes(slot) }"
                   :data-part="slot" :style="freeLayerStyle(slot)" @mousedown="onLayerDown(slot, $event)" />
            </template>
            <img v-if="mouthImg" :src="mouthImg" class="sd-rg-layer" data-part="mouth" :style="freeLayerStyle('head')" />
          </template>
        </div>

        <!-- 画布下方辅助区 -->
        <div class="sd-rg-under">
          <div v-if="boneOn" class="sd-rg-v3tree">
            <span class="sd-rg-v3tree-t">骨骼</span>
            <span v-for="b in BONE_TREE" :key="b.id" class="sd-rg-bone-chip" :class="{ on: selBone === b.id, child: !!b.parent }"
                  @click="selectBoneByName(b.id)">{{ b.label }}</span>
          </div>
          <div v-if="boneOn && selBone" class="sd-rg-v3sel">
            <span class="sd-rg-selbone-nm"><i class="sd-rg-dot" :style="{ background: boneColor(selBone) }"></i>{{ boneLabel(selBone) }}</span>
            <span class="sd-rg-selbone-lbl">角度</span>
            <input type="range" min="-180" max="180" step="1" :value="Math.round(selBoneVal('rotation'))"
                   @input="setSelBoneVal('rotation', +$event.target.value)" class="sd-rg-des-slider" />
            <input type="number" min="-180" max="180" :value="Math.round(selBoneVal('rotation'))"
                   @input="setSelBoneVal('rotation', +$event.target.value)" class="sd-rg-des-num" />°
            <button class="sd-rg-btn" @click="resetSelBone">↺ 归零</button>
          </div>
          <div v-if="!boneOn" class="sd-rg-slots-strip">
            <div v-for="slot in freeSlotRows" :key="slot.key" class="sd-rg-slotrow">
              <div class="sd-rg-slot-label">{{ slot.label }}</div>
              <div class="sd-rg-slot-items">
                <div v-for="it in slot.items" :key="it.id" class="sd-rg-slot-item"
                     :class="{ on: freeParts[slot.key] === it.file, off: freeParts[slot.key] !== it.file }"
                     :title="it.name" @click="pickFree(slot.key, it)">
                  <img :src="it.file" class="sd-rg-slot-img2" />
                  <span class="sd-rg-slot-itname">{{ it.name }}</span>
                </div>
                <div v-if="!slot.items.length" class="sd-rg-slot-empty">该槽位暂无素材</div>
              </div>
            </div>
          </div>
          <div v-if="designerOn" class="sd-rg-designstrip">
            <button class="sd-rg-tb-btn" :class="{ on: designMode === 'static' }" @click="setDesignMode('static')">静态</button>
            <button class="sd-rg-tb-btn" :class="{ on: designMode === 'dynamic' }" @click="setDesignMode('dynamic')">动态</button>
            <span class="sd-rg-tb-sep"></span>
            <input v-model="modName" class="sd-inp" style="width:110px" placeholder="模组名" />
            <button class="sd-rg-tb-btn" @click="saveModV2">💾 存模组</button>
            <span class="sd-rg-tb-sep"></span>
            <span v-for="tp in ['static','dynamic']" :key="tp" class="sd-rg-mod-group">
              <span class="sd-rg-mod-t">{{ tp === 'static' ? '静态' : '动态' }} ({{ modsOf(tp).length }})</span>
              <span v-for="(m,i) in modsOf(tp)" :key="m.id" class="sd-rg-mod-chip" :class="{ on: loadedModId === m.id }" @click="loadModV2(m)">
                {{ m.name }}<button class="sd-rg-mod-del" @click.stop="delModV2(tp,i)">✕</button>
              </span>
            </span>
          </div>
          <div v-if="designerOn && designMode === 'dynamic'" class="sd-rg-tlbar">
            <div class="sd-rg-tl-controls">
              <span class="sd-rg-tl-clock">第 {{ Math.round(currentFrame) }} 帧 / {{ durationFrames }}（{{ (durationFrames / FPS).toFixed(1) }}s）</span>
              <button class="sd-rg-btn" :disabled="!allFrames.length" @click="delKeyAt(selFrame)">🗑 删帧</button>
              <button class="sd-rg-btn" @click="resetDesigner">↺ 回0帧</button>
              <button class="sd-rg-btn" :class="{ on: loopOn }" @click="loopOn = !loopOn">🔁 循环</button>
              <span style="flex:1"></span>
              <button class="sd-rg-btn" @click="zoomPx = zoomPx <= 8 ? 8 : zoomPx - 8">−</button>
              <span class="sd-rg-tl-zoom">{{ zoomPx }}px/帧</span>
              <button class="sd-rg-btn" @click="zoomPx = zoomPx >= 32 ? 32 : zoomPx + 8">＋</button>
            </div>
            <div class="sd-rg-tl-body">
              <div class="sd-rg-tl-inner" :style="{ width: timelineWidth + 'px' }">
                <div class="sd-rg-tl-row">
                  <div class="sd-rg-tl-corner" :style="{ width: TL_LABEL_W + 'px' }"></div>
                  <div class="sd-rg-tl-ruler" @mousedown="seekFromEvent">
                    <div v-for="t in rulerTicks()" :key="t.frame" class="sd-rg-tl-tick" :style="{ left: t.frame * zoomPx + 'px' }">{{ t.sec }}s</div>
                    <div class="sd-rg-tl-ph" :style="{ left: currentFrame * zoomPx + 'px' }"></div>
                  </div>
                </div>
                <div v-for="p in activeParts" :key="p" class="sd-rg-tl-row">
                  <div class="sd-rg-tl-label" :style="{ width: TL_LABEL_W + 'px' }">
                    <i class="sd-rg-dot" :style="{ background: PART_COLOR[p] }"></i>{{ PART_NAME[p] }}
                  </div>
                  <div class="sd-rg-tl-track" @dblclick="addKeyAtPos(p, $event)">
                    <div v-for="kf in (tracks[p] || [])" :key="kf.frame" class="sd-rg-tl-diamond"
                         :class="{ on: selFrame === kf.frame }"
                         :style="{ left: kf.frame * zoomPx + 'px' }"
                         @mousedown="startDragKey(p, kf, $event)"
                         @click.stop="selKey(p, kf)"
                         @dblclick.stop="delKeyAt(kf.frame)"
                         @contextmenu.prevent="openKfMenu(p, kf, $event)"></div>
                    <div class="sd-rg-tl-ph" :style="{ left: currentFrame * zoomPx + 'px' }"></div>
                  </div>
                </div>
              </div>
            </div>
            <div v-if="kfMenu" class="sd-rg-tl-menu" :style="{ left: kfMenu.x + 'px', top: kfMenu.y + 'px' }" @click.stop>
              <div class="sd-rg-tl-mi" @click="kfCopyNext()">⧉ 复制到下一帧</div>
              <div class="sd-rg-tl-mi danger" @click="kfDelCtx()">🗑 删除该帧列</div>
            </div>
          </div>
        </div>
      </div>
    </div>

    <!-- ============ 角色拼装模式（原有） ============ -->
    <div v-else-if="mode === 'role'" class="sd-rg-layout">
      <!-- 左：部件/换装/动作控制 -->
      <div class="sd-rg-panel">
        <div class="sd-rg-sec">
          <div class="sd-rg-sec-t">① 选角色底盘</div>
          <el-select v-model="baseId" placeholder="选择带部件的角色" class="sd-rg-select" size="small" @change="onBaseChange">
            <el-option v-for="b in riggable" :key="b.id" :label="b.name" :value="b.id" />
          </el-select>
          <div v-if="baseNote" class="sd-rg-hint">{{ baseNote }}</div>
        </div>

        <div class="sd-rg-sec" v-if="baseId">
          <div class="sd-rg-sec-t">② 部件图层（点击切换）</div>
          <div class="sd-rg-slots">
            <div v-for="slot in PART_ORDER" :key="slot" class="sd-rg-slot" :class="{ on: partsOn[slot] !== false }" @click="togglePart(slot)">
              <img :src="partSrc(slot)" class="sd-rg-slot-img" />
              <div class="sd-rg-slot-nm">{{ partName(slot) }}</div>
              <div class="sd-rg-slot-eye">{{ partsOn[slot] === false ? '🚫' : '👁' }}</div>
            </div>
          </div>
        </div>

        <div class="sd-rg-sec" v-if="baseId">
          <div class="sd-rg-sec-t">②′ 真实头部库（原片抠图 {{ REAL_HEADS.length }} 个 · 大头 Q 版）</div>
          <div class="sd-rg-play">
            <button class="sd-rg-btn primary" @click="headPicker = true">🎭 打开真实头部选择器</button>
            <button class="sd-rg-btn" v-if="freeParts.head && isRealHead(freeParts.head)" @click="freeParts.head=''; stop()">✕ 还原底盘头</button>
          </div>
          <div v-if="freeParts.head && isRealHead(freeParts.head)" class="sd-rg-hint" style="margin-top:6px;color:#7c5cff">当前头：{{ headName(freeParts.head) }}（已覆盖底盘 head 图层）</div>
          <div v-if="headPicker" class="sd-rg-head-picker">
            <div class="sd-rg-head-picker-h">
              <span>🎭 真实头部库（{{ REAL_HEADS.length }} 个 · 点击即换）</span>
              <button class="sd-rg-btn" @click="headPicker = false">✕ 关闭</button>
            </div>
            <div class="sd-rg-head-grid">
              <div v-for="h in pagedHeads" :key="h.id" class="sd-rg-head-cell" :class="{ on: freeParts.head === h.file }" @click="pickRealHead(h.file)">
                <img :src="h.file" loading="lazy" />
                <span>{{ h.name }}</span>
              </div>
            </div>
            <div class="sd-rg-head-pager">
              <button class="sd-rg-btn" :disabled="headPage <= 1" @click="headPage--">‹ 上一页</button>
              <span>第 {{ headPage }} / {{ headTotalPages }} 页 · 每页 48 个</span>
              <button class="sd-rg-btn" :disabled="headPage >= headTotalPages" @click="headPage++">下一页 ›</button>
            </div>
          </div>
        </div>

        <div class="sd-rg-sec" v-if="baseId">
          <div class="sd-rg-sec-t">③ 换装槽（§8.4：只换皮肤、不动锚点）</div>
          <div v-for="ws in wardrobeSlots" :key="ws.slot" class="sd-rg-wd-row">
            <div class="sd-rg-wd-slot">{{ wdLabel(ws.slot) }}</div>
            <div class="sd-rg-wd-items">
              <div v-for="(it, i) in ws.items" :key="i" class="sd-rg-wd-item"
                   :class="{ on: wdPick[ws.slot] === it.file }" @click="pickWd(ws.slot, it.file)">
                <img :src="it.file" class="sd-rg-wd-img" />
                <span>{{ it.name }}</span>
              </div>
            </div>
          </div>
        </div>

        <div class="sd-rg-sec" v-if="baseId">
          <div class="sd-rg-sec-t">④ 动作调试（§8.3 手法 A + §8.5 特效序列）</div>
          <div class="sd-rg-actions">
            <button v-for="a in ACTIONS" :key="a.name" class="sd-rg-act"
                    :class="{ on: action.name === a.name }" @click="setAction(a.name)">
              {{ a.icon }} {{ a.name }}
            </button>
          </div>
          <div class="sd-rg-play">
            <button class="sd-rg-btn primary" @click="togglePlay">{{ playing ? '⏸ 暂停' : '▶ 播放动作' }}</button>
            <button class="sd-rg-btn" @click="saveRig">💾 保存拼装角色</button>
            <button class="sd-rg-btn" @click="copyRef">📋 复制 @引用</button>
          </div>
          <div v-if="savedTip" class="sd-rg-saved">{{ savedTip }}</div>
        </div>

        <div class="sd-rg-sec" v-if="baseId && !chibiPick">
          <div class="sd-rg-sec-t">⑤ 口型调试（§8.3 嘴部三态）</div>
          <div class="sd-rg-mouth">
            <button v-for="m in MOUTH_STATES" :key="m.v" class="sd-rg-act"
                    :class="{ on: mouthState === m.v }" @click="setMouth(m.v)">
              {{ m.icon }} {{ m.name }}
            </button>
            <button class="sd-rg-act" :class="{ on: mouthAuto }" @click="toggleMouthAuto">{{ mouthAuto ? '⏸ 停自动' : '🔊 台词自动' }}</button>
          </div>
          <input v-model="mouthLine" class="sd-inp sd-rg-mouth-line" placeholder="输入台词，自动按节奏切嘴形（如：哈哈你完蛋了）" />
          <div class="sd-rg-hint">三态：闭嘴（head 自带嘴线）/ 半开（mouth_half）/ 全开（mouth_open）· 自动模式每字 0.14s 半↔全交替</div>
        </div>

        <div class="sd-rg-sec">
          <div class="sd-rg-sec-t">⑥ 女性Q版角色库（成片抠图 · 整身立绘 · 可拼装/调表情动作）</div>
          <div class="sd-rg-chibi-grid">
            <div v-for="c in CHIBI_FEMALES" :key="c.id" class="sd-rg-chibi-cell" :class="{ on: chibiPick === c.id }" @click="pickChibi(c.id)">
              <img :src="c.expressions[0].file" />
              <span>{{ c.name }}</span>
            </div>
          </div>
          <div v-if="chibiCur" class="sd-rg-chibi-cfg">
            <div class="sd-rg-chibi-row">
              <span class="sd-rg-wd-slot">表情</span>
              <div class="sd-rg-wd-items">
                <div v-for="ex in chibiCur.expressions" :key="ex.key" class="sd-rg-wd-item" :class="{ on: chibiExp === ex.file }" @click="chibiExp = ex.file">
                  <img :src="ex.file" class="sd-rg-wd-img" />
                  <span>{{ ex.label }}</span>
                </div>
              </div>
            </div>
            <div class="sd-rg-chibi-row">
              <span class="sd-rg-wd-slot">拼装</span>
              <div class="sd-rg-wd-items">
                <button class="sd-rg-btn" @click="chibiMove(-14, 0)">←</button>
                <button class="sd-rg-btn" @click="chibiMove(14, 0)">→</button>
                <button class="sd-rg-btn" @click="chibiMove(0, -14)">↑</button>
                <button class="sd-rg-btn" @click="chibiMove(0, 14)">↓</button>
                <button class="sd-rg-btn" @click="chibiScale(-0.05)">− 缩小</button>
                <button class="sd-rg-btn" @click="chibiScale(0.05)">＋ 放大</button>
                <button class="sd-rg-btn" @click="chibiRot(15)">⟲ 左转</button>
                <button class="sd-rg-btn" @click="chibiRot(-15)">⟳ 右转</button>
                <button class="sd-rg-btn" @click="chibiReset()">↺ 复位</button>
              </div>
            </div>
            <div class="sd-rg-chibi-row">
              <span class="sd-rg-wd-slot">演示</span>
              <div class="sd-rg-wd-items">
                <button class="sd-rg-btn" :class="{ primary: expDemo }" @click="toggleExpDemo">{{ expDemo ? '⏸ 停表情' : '🎭 表情轮播' }}</button>
                <button class="sd-rg-btn" :class="{ primary: speakDemo }" @click="toggleSpeakDemo">{{ speakDemo ? '⏸ 停说话' : '🗣 说话动画' }}</button>
                <span class="sd-rg-hint" style="font-size:11px">表情=眼睛轮播 · 说话=リップシンク 6 帧口型循环</span>
              </div>
            </div>
            <div class="sd-rg-hint">{{ chibiCur.source }} · 画布内直接拖拽角色移动 · 动作调试见 ④ 按钮 · 表情演示自动切换眼睛/口型</div>
            <div v-if="hasLayers" class="sd-rg-chibi-row" style="margin-top:8px">
              <span class="sd-rg-wd-slot" style="color:#7c5cff">🧩 部位拼装（跨角色自由换装 · 所见即所得）</span>
              <div style="display:flex;flex-wrap:wrap;gap:6px;margin-top:4px">
                <span class="sd-rg-wd-slot" style="background:#f0ebff">头部</span>
                <div v-for="p in chibiCrossParts.head" :key="p.id" class="sd-rg-wd-item" :class="{ on: chibiLayers.head === p.file }" @click="chibiLayers.head = p.file">
                  <img :src="p.file" class="sd-rg-wd-img" /><span>{{ p.roleName }}</span>
                </div>
              </div>
              <div style="display:flex;flex-wrap:wrap;gap:6px;margin-top:4px">
                <span class="sd-rg-wd-slot" style="background:#f0ebff">后发</span>
                <div v-for="p in chibiCrossParts.backhair" :key="p.id" class="sd-rg-wd-item" :class="{ on: chibiLayers.backhair === p.file }" @click="chibiLayers.backhair = p.file">
                  <img :src="p.file" class="sd-rg-wd-img" /><span>{{ p.roleName }}</span>
                </div>
              </div>
              <div style="display:flex;flex-wrap:wrap;gap:6px;margin-top:4px">
                <span class="sd-rg-wd-slot" style="background:#f0ebff">服装</span>
                <div v-for="p in chibiCrossParts.cloth" :key="p.id" class="sd-rg-wd-item" :class="{ on: chibiLayers.cloth === p.file }" @click="chibiLayers.cloth = p.file">
                  <img :src="p.file" class="sd-rg-wd-img" /><span>{{ p.roleName }}</span>
                </div>
              </div>
              <div style="display:flex;flex-wrap:wrap;gap:6px;margin-top:4px">
                <span class="sd-rg-wd-slot" style="background:#f0ebff">眼睛</span>
                <div v-for="p in chibiEyeOptions" :key="p.id" class="sd-rg-wd-item" :class="{ on: chibiEye === p.file }" @click="chibiEye = p.file">
                  <img :src="p.file" class="sd-rg-wd-img" /><span>{{ p.name.replace(chibiCur.name + '·', '') }}</span>
                </div>
              </div>
              <div style="display:flex;flex-wrap:wrap;gap:6px;margin-top:4px">
                <span class="sd-rg-wd-slot" style="background:#f0ebff">口型</span>
                <div v-for="p in chibiMouthOptions" :key="p.id" class="sd-rg-wd-item" :class="{ on: chibiMouth === p.file }" @click="chibiMouth = p.file">
                  <img :src="p.file" class="sd-rg-wd-img" /><span>{{ p.name.replace(chibiCur.name + '·', '') }}</span>
                </div>
              </div>
            </div>
          </div>
        </div>
      </div>

      <!-- 右：实时合成预览 -->
      <div class="sd-rg-preview-wrap" v-if="baseId">
        <div class="sd-rg-preview">
          <div class="sd-rg-stage" ref="stageEl" @mousedown="onStageDown">
            <template v-if="!chibiPick">
            <img v-if="partVisible('body')" :src="partSrc('body')" class="sd-rg-layer" data-part="body" :style="layerStyle('body')" />
            <img v-if="partVisible('leg_r')" :src="partSrc('leg_r')" class="sd-rg-layer" data-part="leg_r" :style="layerStyle('leg_r')" />
            <img v-if="partVisible('leg_l')" :src="partSrc('leg_l')" class="sd-rg-layer" data-part="leg_l" :style="layerStyle('leg_l')" />
            <img v-if="wdPick.pants" :src="wdPick.pants" class="sd-rg-layer" data-part="pants" :style="layerStyle('pants')" />
            <img v-if="wdPick.shoes" :src="wdPick.shoes" class="sd-rg-layer" data-part="shoes" :style="layerStyle('shoes')" />
            <img v-if="partVisible('arm_r')" :src="partSrc('arm_r')" class="sd-rg-layer" data-part="arm_r" :style="layerStyle('arm_r')" />
            <img v-if="partVisible('arm_l')" :src="partSrc('arm_l')" class="sd-rg-layer" data-part="arm_l" :style="layerStyle('arm_l')" />
            <img v-if="wdPick.coat" :src="wdPick.coat" class="sd-rg-layer" data-part="coat" :style="layerStyle('coat')" />
            <img v-if="partVisible('head')" :src="realHeadSrc || partSrc('head')" class="sd-rg-layer" data-part="head" :style="layerStyle('head')" />
            <img v-if="mouthImg" :src="mouthImg" class="sd-rg-layer" data-part="mouth" :style="layerStyle('head')" />
            <img v-if="wdPick.hair" :src="wdPick.hair" class="sd-rg-layer" data-part="hair" :style="layerStyle('hair')" />
            <img v-if="wdPick.accessory" :src="wdPick.accessory" class="sd-rg-layer" data-part="accessory" :style="layerStyle('accessory')" />
            <img v-if="fxShow.punch" :src="FX_PUNCH" class="sd-rg-layer" data-part="fx_punch" :style="fxLayerStyle('punch')" />
            <div v-if="fxShow.flash" class="sd-rg-flash" data-part="fx_flash" :style="fxFlashStyle"></div>
            <div v-if="fxShow.shake" class="sd-rg-shake" data-part="fx_shake" :style="fxShakeStyle"></div>
            </template>
            <template v-if="chibiPick && hasLayers">
              <img :src="chibiLayers.backhair" class="sd-rg-layer" data-part="cb_backhair" :style="chibiLayerStyle('backhair')" />
              <img :src="chibiLayers.cloth" class="sd-rg-layer" data-part="cb_cloth" :style="chibiLayerStyle('cloth')" />
              <img :src="chibiLayers.head" class="sd-rg-layer" data-part="cb_head" :style="chibiLayerStyle('head')" />
              <img v-if="chibiEye" :src="chibiEye" class="sd-rg-layer" data-part="cb_eye" :style="chibiLayerStyle('eye')" />
              <img v-if="chibiMouth" :src="chibiMouth" class="sd-rg-layer" data-part="cb_mouth" :style="chibiLayerStyle('mouth')" />
            </template>
            <img v-else-if="chibiPick && chibiSrc" :src="chibiSrc" class="sd-rg-chibi" :style="chibiStyle" />
          </div>
          <div class="sd-rg-stage-info">512×640 画布 · {{ action.label || action.name }} · 锚点旋转{{ action.fx ? ' · 含特效序列' : '' }}</div>
        </div>
      </div>
      <div v-else class="sd-rg-empty">← 先选一个带部件的角色底盘（当前 {{ riggable.length }} 个可拼装）</div>
    </div>

    <!-- ============ 场景工程模式（原有） ============ -->
    <div v-else class="sd-rg-layout">
      <div class="sd-rg-panel">
        <div class="sd-rg-sec">
          <div class="sd-rg-sec-t">① 选场景（§8.1 场景同理：分层叠放）</div>
          <el-select v-model="sceneSel" placeholder="选择带分层部件的场景" class="sd-rg-select" size="small">
            <el-option v-for="s in sceneable" :key="s.id" :label="s.name" :value="s.id" />
          </el-select>
        </div>

        <div class="sd-rg-sec" v-if="sceneAsset">
          <div class="sd-rg-sec-t">② 可动部件层（§8.2 局部动效 · 循环关键帧首尾相同）</div>
          <div class="sd-rg-layers">
            <div v-for="ly in sceneLayers" :key="ly.key" class="sd-rg-layer-row" :class="{ on: layersOn[ly.key] !== false }" @click="toggleLayer(ly.key)">
              <img :src="ly.file" class="sd-rg-layer-thumb" />
              <div class="sd-rg-layer-nm">{{ ly.name }}</div>
              <div class="sd-rg-layer-anim">{{ animLabel(ly.anim) }}</div>
              <div class="sd-rg-slot-eye">{{ layersOn[ly.key] === false ? '🚫' : '👁' }}</div>
            </div>
          </div>
          <div class="sd-rg-play">
            <button class="sd-rg-btn primary" @click="togglePlay">{{ playing ? '⏸ 暂停' : '▶ 播放动效' }}</button>
            <button class="sd-rg-btn" @click="saveScene">💾 保存场景配置</button>
          </div>
          <div v-if="savedTip" class="sd-rg-saved">{{ savedTip }}</div>
        </div>
      </div>

      <div class="sd-rg-preview-wrap" v-if="sceneAsset">
        <div class="sd-rg-preview">
          <div class="sd-rg-scene-stage">
            <img :src="sceneAsset.file" class="sd-rg-scene-base" />
            <template v-for="ly in sceneLayersOn" :key="ly.key">
              <img :src="ly.file" class="sd-rg-scene-layer" :data-layer="ly.key" :style="sceneLayerStyle(ly)" />
            </template>
          </div>
          <div class="sd-rg-stage-info">1920×1080 场景 · {{ sceneAsset.name }} · {{ sceneLayers.filter(l => layersOn[l.key] !== false).length }}/{{ sceneLayers.length }} 层动效</div>
        </div>
      </div>
      <div v-else class="sd-rg-empty">← 选一个带分层部件的场景（当前 {{ sceneable.length }} 个可编辑）</div>
    </div>
  </div>
</template>

<script setup>
import { ref, computed, onMounted, onBeforeUnmount, watch, nextTick } from 'vue'
import { shadiaoAllAssets, copyText } from '../../composables/useShadiaoData'
import { usePersistedState } from '../../composables/usePersist'
import { useConfirm } from '../../composables/useConfirm'
import { PART_SLOTS, PART_LAYER_ORDER, PART_LIBRARY, PART_FOLLOW, REAL_HEADS, CHIBI_FEMALES, CHIBI_PARTS, CHIBI_EYES, CHIBI_MOUTHS, CHIBI_VOICES, BONE_TREE, BONE_PARTS, BONE_META, BONE_ROOT, BONE_SOCKETS } from '../../data/partLibrary'
import { GIRL_BONE_DEF, RIG_BONE_LABELS, RIG_ACTIONS, poseToTracks } from '../../modules/shadiaoRig/rigPresets'
import { buildSkeleton, updateWorld, render as rigRender, drawBones, pickBone, fkDrag, resetPose } from '../../modules/shadiaoRig/rigEngine'
import { applyPose } from '../../modules/shadiaoRig/rigTimeline'

// ---- 常量 ----
const PART_ORDER = ['head', 'body', 'arm_l', 'arm_r', 'leg_l', 'leg_r']
const WARDROBE_LABEL = { hair: '发型', coat: '上衣', pants: '下装', shoes: '鞋', accessory: '饰品' }
const FX_PUNCH = 'shadiao-assets/expression/sd_expression_004.svg'
const MOUTH_STATES = [
  { v: 'closed', name: '闭嘴', icon: '😐' },
  { v: 'half', name: '半开', icon: '😮' },
  { v: 'open', name: '全开', icon: '😲' },
]
const ANIM_LABEL = { swing: '摆动循环', drift: '漂移循环', float: '漂浮循环', blink: '闪烁循环' }

// 动作库（§8.3 手法 A：部件旋转/位移关键帧；§8.5 打斗挂特效序列）
const ACTIONS = [
  { name: '站桩', icon: '🧍', duration: 2.0, loop: false, label: '默认站姿', tracks: {} },
  { name: '挥手', icon: '👋', duration: 1.4, loop: true, label: '自由拼装=右臂摆 · Q版=头摆+眨眼+张嘴',
    tracks: { arm_r: [ { t: 0, rotation: 0 }, { t: 0.35, rotation: 45 }, { t: 0.7, rotation: -25 }, { t: 1.05, rotation: 35 }, { t: 1.4, rotation: 0 } ] },
    chibiTracks: { head: [ { t: 0, rotation: 0 }, { t: 0.35, rotation: 8 }, { t: 0.7, rotation: -6 }, { t: 1.05, rotation: 8 }, { t: 1.4, rotation: 0 } ],
                   face: [ { t: 0, eye: 0, mouth: 0 }, { t: 0.35, eye: 1, mouth: 9 }, { t: 0.7, eye: 0, mouth: 0 }, { t: 1.05, eye: 1, mouth: 9 }, { t: 1.4, eye: 0, mouth: 0 } ] } },
  { name: '走路', icon: '🚶', duration: 1.2, loop: true, label: '自由拼装=双腿交替 · Q版=蹦跳+头摆',
    tracks: { leg_l: [ { t: 0, rotation: 25 }, { t: 0.3, rotation: -25 }, { t: 0.6, rotation: 25 }, { t: 0.9, rotation: -25 }, { t: 1.2, rotation: 25 } ],
              leg_r: [ { t: 0, rotation: -25 }, { t: 0.3, rotation: 25 }, { t: 0.6, rotation: -25 }, { t: 0.9, rotation: 25 }, { t: 1.2, rotation: -25 } ],
              body: [ { t: 0, dy: 0 }, { t: 0.3, dy: -6 }, { t: 0.6, dy: 0 }, { t: 0.9, dy: -6 }, { t: 1.2, dy: 0 } ] },
    chibiTracks: { body: [ { t: 0, dy: 0 }, { t: 0.3, dy: -8 }, { t: 0.6, dy: 0 }, { t: 0.9, dy: -8 }, { t: 1.2, dy: 0 } ],
                   head: [ { t: 0, dy: 0, rotation: 0 }, { t: 0.3, dy: -8, rotation: 5 }, { t: 0.6, dy: 0, rotation: -3 }, { t: 0.9, dy: -8, rotation: 5 }, { t: 1.2, dy: 0, rotation: 0 } ],
                   face: [ { t: 0, eye: 0, mouth: 0 } ] } },
  { name: '点头', icon: '🙇', duration: 1.0, loop: true, label: '头部 ±12° 上下点（Q版+开口）',
    tracks: { head: [ { t: 0, rotation: 0 }, { t: 0.25, rotation: 14 }, { t: 0.5, rotation: -6 }, { t: 0.75, rotation: 12 }, { t: 1.0, rotation: 0 } ] },
    chibiTracks: { head: [ { t: 0, rotation: 0 }, { t: 0.25, rotation: 14 }, { t: 0.5, rotation: -6 }, { t: 0.75, rotation: 12 }, { t: 1.0, rotation: 0 } ],
                   face: [ { t: 0, eye: 0, mouth: 0 }, { t: 0.25, eye: 0, mouth: 1 }, { t: 0.5, eye: 0, mouth: 1 }, { t: 0.75, eye: 0, mouth: 1 }, { t: 1.0, eye: 0, mouth: 0 } ] } },
  { name: '摇头', icon: '🙅', duration: 1.0, loop: true, label: '头部左右甩 ±20°',
    tracks: { head: [ { t: 0, rotation: 0 }, { t: 0.2, rotation: -20 }, { t: 0.4, rotation: 15 }, { t: 0.6, rotation: -16 }, { t: 0.8, rotation: 10 }, { t: 1.0, rotation: 0 } ] },
    chibiTracks: { head: [ { t: 0, rotation: 0 }, { t: 0.2, rotation: -20 }, { t: 0.4, rotation: 15 }, { t: 0.6, rotation: -16 }, { t: 0.8, rotation: 10 }, { t: 1.0, rotation: 0 } ],
                   face: [ { t: 0, eye: 0, mouth: 0 } ] } },
  { name: '打斗', icon: '🥊', duration: 1.6, loop: false, label: '自由拼装=冲拳 · Q版=前倾+瞪眼+开口+特效', fx: true,
    tracks: { arm_r: [ { t: 0, rotation: -30 }, { t: 0.2, rotation: 90 }, { t: 0.4, rotation: 10 }, { t: 0.6, rotation: 80 }, { t: 0.8, rotation: 0 } ],
              arm_l: [ { t: 0, rotation: 10 }, { t: 0.3, rotation: -40 }, { t: 0.5, rotation: 20 }, { t: 0.8, rotation: 10 } ],
              body: [ { t: 0.2, dy: 0 }, { t: 0.4, dy: -8 }, { t: 0.6, dy: 0 } ] },
    chibiTracks: { body: [ { t: 0, rotation: 0 }, { t: 0.2, rotation: 6, dy: 0 }, { t: 0.4, rotation: -2, dy: -6 }, { t: 0.7, rotation: 4, dy: 0 }, { t: 1.0, rotation: 0 } ],
                   head: [ { t: 0, rotation: 0 }, { t: 0.2, rotation: 10 }, { t: 0.4, rotation: -4 }, { t: 0.7, rotation: 8 }, { t: 1.0, rotation: 0 } ],
                   face: [ { t: 0, eye: 0, mouth: 0 }, { t: 0.15, eye: 2, mouth: 3 }, { t: 0.5, eye: 2, mouth: 3 }, { t: 1.0, eye: 0, mouth: 0 } ] } },
  { name: '受击', icon: '💥', duration: 1.2, loop: false, label: 'Q版=头后仰+驚恐+颤抖 · 自由=后仰+挥手', fx: true,
    tracks: { head: [ { t: 0, rotation: 0 }, { t: 0.2, rotation: -25 }, { t: 0.5, rotation: 18 }, { t: 0.8, rotation: -10 }, { t: 1.2, rotation: -22 } ],
              body: [ { t: 0.2, dy: 0 }, { t: 0.3, dy: 10 }, { t: 0.5, dy: 6 }, { t: 0.7, dy: 10 }, { t: 1.2, dy: 8 } ],
              arm_r: [ { t: 0, rotation: 0 }, { t: 0.3, rotation: -50 }, { t: 1.2, rotation: -40 } ],
              arm_l: [ { t: 0, rotation: 0 }, { t: 0.3, rotation: 40 }, { t: 1.2, rotation: 30 } ] },
    chibiTracks: { head: [ { t: 0, rotation: 0 }, { t: 0.2, rotation: -25 }, { t: 0.5, rotation: 18 }, { t: 0.8, rotation: -10 }, { t: 1.2, rotation: -22 } ],
                   body: [ { t: 0.2, dy: 0 }, { t: 0.3, dy: 10 }, { t: 0.5, dy: 6 }, { t: 0.7, dy: 10 }, { t: 1.2, dy: 8 } ],
                   face: [ { t: 0, eye: 0, mouth: 0 }, { t: 0.2, eye: 4, mouth: 2 }, { t: 0.5, eye: 4, mouth: 2 }, { t: 1.2, eye: 0, mouth: 0 } ] } },
]

// ---- 一键骨架（2026-09-30：旧体系预设（古风/熊猫头/校服/火柴人）已随素材删除，唯一体系 = 13 骨骨骼绑定） ----
const PRESETS = [
  { key: 'bone_girl', icon: '🎀', name: '粉裙少女（骨骼）', bone: true },
]

// ---- 状态 ----
const mode = ref('free')
const riggable = computed(() => shadiaoAllAssets.value.filter((a) => Array.isArray(a.parts) && a.parts.length))
const sceneable = computed(() => shadiaoAllAssets.value.filter((a) => Array.isArray(a.layers) && a.layers.length))
const baseId = ref('sd_role_007')
const sceneSel = ref('scene_indoor_class')
const baseAsset = computed(() => shadiaoAllAssets.value.find((a) => a.id === baseId.value) || null)
const sceneAsset = computed(() => shadiaoAllAssets.value.find((a) => a.id === sceneSel.value) || null)
const sceneLayers = computed(() => (sceneAsset.value && Array.isArray(sceneAsset.value.layers)) ? sceneAsset.value.layers : [])
const sceneLayersOn = computed(() => sceneLayers.value.filter((l) => layersOn.value[l.key] !== false))
const baseNote = computed(() => (baseAsset.value ? `锚点：肩(${baseAsset.value.parts.find(p => p.part === 'arm_l')?.anchor.x},${baseAsset.value.parts.find(p => p.part === 'arm_l')?.anchor.y}) 髋(${baseAsset.value.parts.find(p => p.part === 'leg_l')?.anchor.x},${baseAsset.value.parts.find(p => p.part === 'leg_l')?.anchor.y})` : ''))
const partsOn = ref({})
const wdPick = ref({})
const layersOn = ref({})
const action = ref({ ...ACTIONS[0], label: ACTIONS[0].label })
const playing = ref(false)
const savedTip = ref('')
const stageEl = ref(null)
const fxShow = ref({ punch: false, flash: false, shake: false })
const mouthState = ref('closed')
const mouthAuto = ref(false)
const mouthLine = ref('哈哈你完蛋了，今天必须让你尝尝我的厉害！')
let mouthTimer = 0
let mouthIdx = 0
let timerId = 0
let animStart = 0

// ---- 动作设计器 v2（关键帧轨道 · 7 档缓动 · 最短弧插值）----
// 13骨骨骼模式：boneOn=true 时 activeParts=14 骨（body+13），否则 6 部位
const DESIGN_PARTS = ['head', 'body', 'arm_l', 'arm_r', 'leg_l', 'leg_r']
const boneOn = ref(false)
const activeParts = computed(() => (boneOn.value ? BONE_PARTS : DESIGN_PARTS))
const PART_NAME = Object.assign({ head: '头', body: '身体', arm_l: '左臂', arm_r: '右臂', leg_l: '左腿', leg_r: '右腿' },
  Object.fromEntries(BONE_TREE.map((b) => [b.id, b.label])))
const PART_COLOR = Object.assign({ head: '#e53935', body: '#7c5cff', arm_l: '#43a047', arm_r: '#1e88e5', leg_l: '#fb8c00', leg_r: '#8e24aa' },
  { arm_l_upper: '#43a047', arm_l_lower: '#2e7d32', arm_l_hand: '#81c784', arm_r_upper: '#1e88e5', arm_r_lower: '#1565c0', arm_r_hand: '#64b5f6',
    leg_l_upper: '#fb8c00', leg_l_lower: '#ef6c00', leg_l_foot: '#ffb74d', leg_r_upper: '#8e24aa', leg_r_lower: '#6a1b9a', leg_r_foot: '#ce93d8' })

// ---- 13骨动作模板（骨骼模式专用 · 弯肘/抬腿/走路协调）----
const BONE_ACTIONS = RIG_ACTIONS

const EASINGS = [
  { v: 'linear', l: '线性' },
  { v: 'easeIn', l: '缓入' },
  { v: 'easeOut', l: '缓出' },
  { v: 'easeInOut', l: '缓入缓出' },
  { v: 'step', l: '阶梯' },
  { v: 'bounce', l: '弹跳' },
  { v: 'elastic', l: '弹性' },
]
const FPS = 24
const TL_LABEL_W = 92
function blankPose() {
  const bp = {}
  for (const p of activeParts.value) bp[p] = p === 'body' ? { rotation: 0, dy: 0 } : { rotation: 0 }
  return bp
}
function clonePose(p) { return JSON.parse(JSON.stringify(p || blankPose())) }
function emptyTracks() {
  const tr = {}
  for (const p of activeParts.value) tr[p] = []
  return tr
}
const designMode = ref('static')
const designerOn = ref(false)
const curPose = ref(blankPose())
const tracks = ref(emptyTracks())
const selFrame = ref(0)
const currentFrame = ref(0)
const loopOn = ref(true)
const designerPlaying = ref(false)
const modName = ref('')
const loadedModId = ref('')
const v2Mods = usePersistedState('shadiao_action_mods_v2', { items: [] })
const zoomPx = ref(16)
const kfMenu = ref(null)
const freeStageEl = ref(null)
let designerAnimStart = 0

// 7 档缓动纯函数（f:0-1 → 0-1）
function ease(f, name) {
  switch (name) {
    case 'easeIn': return f * f * f
    case 'easeOut': return 1 - Math.pow(1 - f, 3)
    case 'easeInOut': return f < 0.5 ? 4 * f * f * f : 1 - Math.pow(-2 * f + 2, 3) / 2
    case 'step': return f < 1 ? 0 : 1
    case 'bounce': {
      const n1 = 7.5625, d1 = 2.75
      if (f < 1 / d1) return n1 * f * f
      if (f < 2 / d1) return n1 * (f -= 1.5 / d1) * f + 0.75
      if (f < 2.5 / d1) return n1 * (f -= 2.25 / d1) * f + 0.9375
      return n1 * (f -= 2.625 / d1) * f + 0.984375
    }
    case 'elastic': {
      if (f === 0 || f === 1) return f
      const p = 0.3
      return Math.pow(2, -10 * f) * Math.sin((f - p / 4) * (2 * Math.PI) / p) + 1
    }
    case 'linear':
    default: return f
  }
}
// 角度最短弧（差 wrap 到 [-180,180]，禁止反向转大圈）
function shortestArc(a, b) {
  let d = ((b - a + 540) % 360) - 180
  if (d <= -180) d = 180
  return d
}
// 动态总帧数 = 所有部位最后关键帧 max +1（≥1）
const durationFrames = computed(() => {
  let max = 0
  for (const p of activeParts.value) {
    const kfs = tracks.value[p] || []
    if (kfs.length) max = Math.max(max, kfs[kfs.length - 1].frame)
  }
  return Math.max(1, max + 1)
})
const allFrames = computed(() => {
  const st = new Set()
  for (const p of activeParts.value) for (const k of (tracks.value[p] || [])) st.add(k.frame)
  return [...st].sort((a, b) => a - b)
})

// ---- 自由拼装状态 ----
const freeParts = ref({})
const presetKey = ref('bone_girl')

const libBySlot = computed(() => {
  const m = {}
  for (const it of PART_LIBRARY) {
    ;(m[it.slot] = m[it.slot] || []).push(it)
  }
  return m
})
const freeSlotRows = computed(() => PART_SLOTS.map((s) => ({ key: s.key, label: s.label, items: libBySlot.value[s.key] || [] })))
const hasFreeBody = computed(() => !!freeParts.value.body)
// ---- 真实头部库（大头 Q 版：46% 宽 · 顶部 6% 起） ----
const headPicker = ref(false)
const headPage = ref(1)
const HEAD_PAGE_SIZE = 48
const headTotalPages = computed(() => Math.max(1, Math.ceil(REAL_HEADS.length / HEAD_PAGE_SIZE)))
const pagedHeads = computed(() => REAL_HEADS.slice((headPage.value - 1) * HEAD_PAGE_SIZE, headPage.value * HEAD_PAGE_SIZE))
function isRealHead(file) { return typeof file === 'string' && file.startsWith('shadiao-assets/heads/') }
const realHeadSrc = computed(() => (isRealHead(freeParts.value.head) ? freeParts.value.head : ''))
function headName(file) {
  const h = REAL_HEADS.find((x) => x.file === file)
  return h ? h.name : (file || '无')
}
function pickRealHead(file) {
  freeParts.value.head = freeParts.value.head === file ? '' : file
  // 真实头 = 原片完整头部（自带发型/表情/头饰）→ 自动清掉 SVG 装饰层，防止叠穿
  if (freeParts.value.head) {
    for (const k of ['hair', 'headwear', 'face']) freeParts.value[k] = ''
    // role 模式换装槽装饰同样清掉
    for (const k of ['hair', 'accessory']) wdPick.value[k] = ''
  }
  presetKey.value = ''
  stop()
}
const freeCount = computed(() => Object.values(freeParts.value).filter(Boolean).length)
const presetName = computed(() => (PRESETS.find((p) => p.key === presetKey.value) || {}).name || '')

function partAnchor(slot) {
  // 骨骼六件用自身锚点；装饰层跟随 PART_FOLLOW 的骨骼锚点
  const libIt = (libBySlot.value[slot] || []).find((it) => it.file === freeParts.value[slot])
  if (libIt && libIt.anchor) return libIt.anchor
  const follow = PART_FOLLOW[slot]
  if (follow) {
    const fIt = (libBySlot.value[follow] || []).find((it) => it.file === freeParts.value[follow])
    if (fIt && fIt.anchor) return fIt.anchor
    const slotDef = PART_SLOTS.find((s) => s.key === follow)
    if (slotDef && slotDef.anchor) return slotDef.anchor
  }
  return { x: 256, y: 320 }
}
function freeLayerStyle(slot) {
  // 真实头部：大头 Q 版比例（头占画布宽 46% · 顶部 6% 起 · 锚点=头中心偏下）
  if (slot === 'head' && isRealHead(freeParts.value.head)) {
    const st = animState.value[slot] || {}
    const rot = st.rotation || 0
    const dy = st.dy || 0
    return {
      width: '62%', height: 'auto', left: '19%', top: '1%',
      transform: `translateY(${dy}px) rotate(${rot}deg)`,
      transformOrigin: '50% 60%',
    }
  }
  const a = partAnchor(slot)
  const w = 512, h = 640
  const st = animState.value[slot] || {}
  const rot = st.rotation || 0
  const dy = st.dy || 0
  return {
    transform: `translateY(${dy}px) rotate(${rot}deg)`,
    transformOrigin: `${(a.x / w) * 100}% ${(a.y / h) * 100}%`,
  }
}
function pickFree(slot, it) {
  // 点选即换（所见即所得）；再点同项 = 取消
  freeParts.value[slot] = freeParts.value[slot] === it.file ? '' : it.file
  presetKey.value = ''
}
function loadPreset(key) {
  const p = PRESETS.find((x) => x.key === key)
  if (!p) return
  if (p.bone) {
    // 骨骼预设：进入 13 骨骨骼模式（含素材加载/初始化），清空自由槽位
    freeParts.value = {}
    if (!boneOn.value) toggleBone()
  } else {
    freeParts.value = { ...p.parts }
    boneOn.value = false
  }
  presetKey.value = key
  stop()
}
function randomFree() {
  const pick = (arr) => arr.length ? arr[Math.floor(Math.random() * arr.length)].file : ''
  const np = {}
  for (const slot of PART_SLOTS) {
    if (slot.key === 'head' && Math.random() < 0.6) {
      np.head = REAL_HEADS[Math.floor(Math.random() * REAL_HEADS.length)].file
      np.hair = ''; np.headwear = ''; np.face = ''
      continue
    }
    np[slot.key] = pick(libBySlot.value[slot.key] || [])
  }
  // 保证六件骨骼都有
  freeParts.value = np
  presetKey.value = ''
  stop()
}
function clearFree() {
  freeParts.value = {}
  presetKey.value = ''
  stop()
}
function freeRigName() {
  const headIt = (libBySlot.value.head || []).find((it) => it.file === freeParts.value.head)
  const coatIt = (libBySlot.value.coat || []).find((it) => it.file === freeParts.value.coat)
  const hairIt = (libBySlot.value.hair || []).find((it) => it.file === freeParts.value.hair)
  const nm = [(hairIt || {}).name, (coatIt || {}).name, '角色'].filter(Boolean).join('·')
  return nm || '自定义角色'
}
function saveFreeRig() {
  let cfg
  if (boneOn.value) {
    // 骨骼引擎 V2：保存骨骼 rig（动作 + 表情 + 部位库），分镜注入后由后端 bone_v2 分支渲染
    cfg = {
      id: 'rig_' + Date.now(),
      name: freeRigName(),
      baseId: 'free',
      bone_v2: true,
      parts_base: 'shadiao-assets/role/parts_qb/girl_pink_bone_ready/',
      action: action.value.name,
      face: boneFace.value,
    }
    // 当前加载的自定义动作模组一并保存（静态 pose → tracks / 动态 tracks）
    const lm = v2Mods.items.find((m) => m.id === loadedModId.value)
    if (lm) {
      if (lm.type === 'static') {
        cfg.tracks = poseToTracks(lm.pose || {})
        cfg.loop_dur = 0
      } else {
        cfg.tracks = JSON.parse(JSON.stringify(lm.tracks || {}))
        cfg.loop_dur = (lm.durationFrames || 30) / (lm.fps || 20)
      }
    }
  } else {
    cfg = {
      id: 'rig_' + Date.now(),
      name: freeRigName(),
      baseId: 'free',
      parts: Object.fromEntries(PART_ORDER.map((p) => [p, freeParts.value[p] || null])),
      wardrobe: {
        hair: freeParts.value.hair || '', headwear: freeParts.value.headwear || '', coat: freeParts.value.coat || '',
        pants: freeParts.value.pants || '', shoes: freeParts.value.shoes || '', acc: freeParts.value.acc || '',
        face: freeParts.value.face || '', accessory: freeParts.value.acc || '',
      },
      action: action.value.name,
      anchor: Object.fromEntries(PART_ORDER.map((p) => [p, partAnchor(p)])),
    }
  }
  const rigs = usePersistedState('shadiao_rigs', { items: [] })
  rigs.items.push(cfg)
  savedTip.value = `已保存独立角色「${cfg.name}」(${cfg.id}) → 可复制 @${cfg.name} 到分镜`
  setTimeout(() => (savedTip.value = ''), 4000)
}
async function copyFreeRef() {
  const ok = await copyText('@' + freeRigName())
  savedTip.value = ok ? '已复制 @引用' : '复制失败'
  setTimeout(() => (savedTip.value = ''), 3000)
}

// ---- 角色部件（原有） ----
function partMeta(part) {
  const base = baseAsset.value
  if (!base) return null
  return (base.parts || []).find((p) => p.part === part) || null
}
function partName(part) {
  const m = partMeta(part)
  return m ? m.name : part
}
function partSrc(part) {
  const m = partMeta(part)
  return m ? m.file : ''
}
function partVisible(part) {
  return partsOn.value[part] !== false
}
function togglePart(part) {
  partsOn.value[part] = partsOn.value[part] === false ? true : false
}
function pickWd(slot, file) {
  wdPick.value[slot] = wdPick.value[slot] === file ? '' : file
}
function wdLabel(slot) { return WARDROBE_LABEL[slot] || slot }

// ---- 场景部件（原有） ----
function toggleLayer(key) {
  layersOn.value[key] = layersOn.value[key] === false ? true : false
}
function animLabel(anim) { return ANIM_LABEL[anim] || anim }

// 图层样式：锚点作为旋转原点（百分比），动作帧驱动 transform
function layerStyle(part) {
  // 真实头：大头 Q 版比例（与自由拼装一致）
  if (part === 'head' && isRealHead(freeParts.value.head)) {
    const st = animState.value[part] || {}
    const rot = st.rotation || 0
    const dy = st.dy || 0
    return {
      width: '62%', height: 'auto', left: '19%', top: '1%',
      transform: `translateY(${dy}px) rotate(${rot}deg)`,
      transformOrigin: '50% 60%',
    }
  }
  const m = partMeta(part)
  const w = 512, h = 640
  let ox = 50, oy = 50
  if (m && m.anchor) { ox = (m.anchor.x / w) * 100; oy = (m.anchor.y / h) * 100 }
  const st = animState.value[part] || {}
  const rot = st.rotation || 0
  const dy = st.dy || 0
  return {
    transform: `translateY(${dy}px) rotate(${rot}deg)`,
    transformOrigin: `${ox}% ${oy}%`,
  }
}

// 场景层样式：dx/dy/rotation/opacity 关键帧（1920×1080 舞台）
function sceneLayerStyle(ly) {
  const st = animState.value[ly.key] || {}
  const dx = st.dx || 0, dy = st.dy || 0, rot = st.rotation || 0, op = st.opacity !== undefined ? st.opacity : 1
  let ox = 50, oy = 50
  if (ly.anchor) { ox = (ly.anchor.x / 1920) * 100; oy = (ly.anchor.y / 1080) * 100 }
  return {
    transform: `translate(${dx}px, ${dy}px) rotate(${rot}deg)`,
    transformOrigin: `${ox}% ${oy}%`,
    opacity: op,
  }
}

// §8.5 特效序列样式
function fxLayerStyle() {
  const st = animState.value.fx || {}
  const scale = st.punchScale !== undefined ? st.punchScale : 0
  return { transform: `translate(-50%,-50%) scale(${scale})`, opacity: st.punchOp !== undefined ? st.punchOp : 0 }
}
const fxFlashStyle = computed(() => {
  const st = animState.value.fx || {}
  return { opacity: st.flashOp !== undefined ? st.flashOp : 0 }
})
const fxShakeStyle = computed(() => {
  const st = animState.value.fx || {}
  const sx = st.shakeX !== undefined ? st.shakeX : 0
  return { transform: `translate(${sx}px, 0px)` }
})

// ---- 动作/动效插值引擎（keyframes 通用模型 §8.8）----
const animState = ref({})
function evalAction(t, duration, tracks, fx) {
  const st = {}
  for (const part of Object.keys(tracks || {})) {
    const kfs = tracks[part]
    if (!kfs || !kfs.length) continue
    let s = kfs[0], e = kfs[kfs.length - 1]
    for (let i = 0; i < kfs.length - 1; i++) {
      if (t >= kfs[i].t && t <= kfs[i + 1].t) { s = kfs[i]; e = kfs[i + 1]; break }
    }
    const span = e.t - s.t || 1e-6
    const f = Math.min(1, Math.max(0, (t - s.t) / span))
    const out = {}
    for (const k of ['rotation', 'dy', 'dx', 'opacity']) {
      if (s[k] !== undefined && e[k] !== undefined) out[k] = s[k] + (e[k] - s[k]) * f
    }
    // face 表情帧：离散取值（取当前段起点）
    if (s.eye !== undefined) out.eye = s.eye
    if (s.mouth !== undefined) out.mouth = s.mouth
    st[part] = out
  }
  if (fx) {
    const fxState = {}
    fxState.punchScale = t >= 0.15 && t <= 0.4 ? ((t - 0.15) / 0.25) * 1.2 : 0
    fxState.punchOp = t >= 0.15 && t <= 0.4 ? 1 : 0
    fxState.flashOp = t >= 0.35 && t <= 0.5 ? (t < 0.42 ? (t - 0.35) / 0.07 : 1 - (t - 0.42) / 0.08) : 0
    const shakeOn = t >= 0.25 && t <= 0.65
    fxState.shakeX = shakeOn ? Math.sin(t * 80) * 6 : 0
    st.fx = fxState
  }
  return st
}
function tick(now) {
  if (!playing.value) return
  if (designerOn.value && mode.value !== 'scene') { designerTick(now); return }
  if (!animStart) animStart = now
  let el = (now - animStart) / 1000
  if (mode.value === 'scene') {
    const dur = Math.max(2.4, ...sceneLayers.value.map((l) => (l.keyframes && l.keyframes.length ? l.keyframes[l.keyframes.length - 1].t : 0)))
    el = el % dur
    const st = {}
    for (const ly of sceneLayers.value) {
      const kfs = ly.keyframes || []
      if (!kfs.length) continue
      let s = kfs[0], e = kfs[kfs.length - 1]
      for (let i = 0; i < kfs.length - 1; i++) {
        if (el >= kfs[i].t && el <= kfs[i + 1].t) { s = kfs[i]; e = kfs[i + 1]; break }
      }
      const span = e.t - s.t || 1e-6
      const f = Math.min(1, Math.max(0, (el - s.t) / span))
      const out = {}
      const p = s.prop || 'rotation'
      if (s.value !== undefined && e.value !== undefined) out[p] = s.value + (e.value - s.value) * f
      st[ly.key] = out
    }
    animState.value = st
    return
  }
  // role / free：角色动作（track 部件名相同）；Q版（chibiPick）用 chibiTracks 部位组合动画
  const dur = action.value.duration || 2
  const isCb = !!chibiPick.value
  const tr = isCb ? (action.value.chibiTracks || action.value.tracks) : action.value.tracks
  if (action.value.loop) el = el % dur
  else if (el > dur) { animState.value = evalAction(dur, dur, tr, action.value.fx); updateFxShow(dur); applyChibiFace(dur, tr); stop(); return }
  animState.value = evalAction(el, dur, tr, action.value.fx)
  applyChibiFace(el, tr)
  updateFxShow(el)
}
// Q版表情帧应用：face 关键帧 → cb_eye/cb_mouth src（离散段取值）
function applyChibiFace(t, tr) {
  if (!chibiPick.value || !tr || !tr.face || !tr.face.length) return
  const vs = chibiVoiceOptions.value || []
  const kfs = tr.face
  let cur = kfs[0]
  for (let i = 0; i < kfs.length; i++) {
    if (t >= kfs[i].t) cur = kfs[i]
  }
  if (cur.eye !== undefined && chibiEyeOptions.value[cur.eye]) chibiEye.value = chibiEyeOptions.value[cur.eye].file
  if (cur.mouth !== undefined) {
    if (cur.mouth === 9 && vs.length) chibiMouth.value = vs[Math.floor(t / 0.13) % vs.length].file
    else if (chibiMouthOptions.value[cur.mouth]) chibiMouth.value = chibiMouthOptions.value[cur.mouth].file
  }
}
function updateFxShow(t) {
  fxShow.value.punch = action.value.fx && t >= 0.15 && t <= 0.4
  fxShow.value.flash = action.value.fx && t >= 0.35 && t <= 0.5
  fxShow.value.shake = action.value.fx && t >= 0.25 && t <= 0.65
}
function togglePlay() {
  if (playing.value) { stop(); return }
  animStart = 0
  designerAnimStart = 0
  if (designerOn.value && mode.value !== 'scene') designerPlaying.value = true
  playing.value = true
  timerId = setInterval(() => tick(performance.now()), 16)
}
function stop() {
  playing.value = false
  designerPlaying.value = false
  if (timerId) { clearInterval(timerId); timerId = 0 }
  if (designerOn.value && mode.value !== 'scene') {
    animState.value = evalDesigner(0)
    return
  }
  animState.value = (mode.value === 'scene')
    ? {}
    : evalAction(action.value.duration || 2, action.value.duration || 2, action.value.tracks, action.value.fx)
  // Q 版恢复默认表情
  if (chibiPick.value) {
    chibiEye.value = chibiLayers.value.eye
    chibiMouth.value = chibiLayers.value.mouth
  }
  fxShow.value = { punch: false, flash: false, shake: false }
}
function setAction(name) {
  const a = ACTIONS.find((x) => x.name === name)
  if (!a) return
  action.value = { ...a }
  stop()
}

// ---- 动作设计器 v2：插值 / 编辑 / 时间轴 / 拖拽 / 保存 / 加载 / 迁移 ----
function evalDesigner(frame) {
  const st = {}
  if (designMode.value === 'static') {
    for (const p of activeParts.value) st[p] = { ...(curPose.value[p] || {}) }
    return st
  }
  const tr = tracks.value
  for (const p of activeParts.value) {
    const kfs = tr[p]
    if (!kfs || !kfs.length) { st[p] = { rotation: 0, dy: 0 }; continue }
    if (frame <= kfs[0].frame) { st[p] = { rotation: kfs[0].rotation || 0, dy: kfs[0].dy || 0 }; continue }
    const last = kfs[kfs.length - 1]
    if (frame >= last.frame) { st[p] = { rotation: last.rotation || 0, dy: last.dy || 0 }; continue }
    let s2 = kfs[0], e = last
    for (let k = 0; k < kfs.length - 1; k++) {
      if (frame >= kfs[k].frame && frame <= kfs[k + 1].frame) { s2 = kfs[k]; e = kfs[k + 1]; break }
    }
    const span = (e.frame - s2.frame) || 1e-6
    const f = Math.min(1, Math.max(0, (frame - s2.frame) / span))
    const fe = ease(f, s2.easing || 'linear')
    const rot = (s2.rotation || 0) + shortestArc(s2.rotation || 0, e.rotation || 0) * fe
    const dy = (s2.dy || 0) + ((e.dy || 0) - (s2.dy || 0)) * f
    st[p] = { rotation: rot, dy }
  }
  return st
}
function designerTick(now) {
  if (!designerAnimStart) designerAnimStart = now
  const el = (now - designerAnimStart) / 1000
  if (designMode.value === 'static') { animState.value = evalDesigner(0); if (boneOn.value) drawBonePose(animState.value); return }
  const total = durationFrames.value
  let fr = el * FPS
  if (loopOn.value) { fr = fr % total }
  else if (fr >= total - 1) { fr = total - 1; animState.value = evalDesigner(fr); if (boneOn.value) drawBonePose(animState.value); stop(); return }
  currentFrame.value = fr
  animState.value = evalDesigner(fr)
  if (boneOn.value) drawBonePose(animState.value)
}
// 当前选中帧某部位的关键帧（无则 null）
function kfAt(p, frame) {
  const kfs = tracks.value[p] || []
  return kfs.find((k) => k.frame === frame) || null
}
// 确保某部位在 frame 有关键帧（无则按当前插值姿态新建）
function ensureKf(p, frame) {
  let kf = kfAt(p, frame)
  if (kf) return kf
  const cur = evalDesigner(frame)[p] || {}
  kf = { frame, rotation: Math.round(cur.rotation || 0), dy: Math.round(cur.dy || 0), easing: 'linear' }
  if (!tracks.value[p]) tracks.value[p] = []
  tracks.value[p].push(kf)
  tracks.value[p].sort((a, b) => a.frame - b.frame)
  return kf
}
function poseVal(p, k) {
  if (designMode.value === 'static') {
    const v = (curPose.value[p] || {})[k]
    return v === undefined ? 0 : v
  }
  const kf = kfAt(p, selFrame.value)
  if (kf) { const v = kf[k]; return v === undefined ? 0 : v }
  const cur = evalDesigner(selFrame.value)[p] || {}
  const v = cur[k]
  return v === undefined ? 0 : v
}
function setPoseVal(p, k, v) {
  if (designMode.value === 'static') {
    curPose.value[p] = curPose.value[p] || {}
    curPose.value[p][k] = v
  } else {
    ensureKf(p, selFrame.value)[k] = v
  }
  syncDesigner()
}
function curEasing(p) {
  const kf = kfAt(p, selFrame.value)
  return kf ? (kf.easing || 'linear') : 'linear'
}
function easingDisabled(p) { return !kfAt(p, selFrame.value) }
function setEasing(p, v) {
  const kf = kfAt(p, selFrame.value)
  if (kf) { kf.easing = v; syncDesigner() }
}
function syncDesigner() {
  animState.value = evalDesigner(designMode.value === 'static' ? 0 : currentFrame.value)
  if (boneOn.value) drawBonePose(animState.value)
}
// ---- 骨骼引擎 V2（对标 Spine Runtimes：骨骼树 + 世界矩阵 + slot 渲染；FK 拖拽；17 内置模组）----
// 头部表情（Spine Slot 附件切换：head slot 换 src 即换表情）
const boneFace = ref('normal')
const BONE_FACES = {
  normal: 'shadiao-assets/role/parts_qb/girl_pink_bone_ready/head.png',
  happy: 'shadiao-assets/role/parts_qb/girl_pink_bone_ready/head_happy.png',
  angry: 'shadiao-assets/role/parts_qb/girl_pink_bone_ready/head_angry.png',
  shock: 'shadiao-assets/role/parts_qb/girl_pink_bone_ready/head_shock.png',
  sad: 'shadiao-assets/role/parts_qb/girl_pink_bone_ready/head_sad.png',
}
const BONE_FACE_LIST = [
  { k: 'normal', icon: '😐', name: '正常' },
  { k: 'happy', icon: '😊', name: '开心' },
  { k: 'angry', icon: '😠', name: '生气' },
  { k: 'shock', icon: '😲', name: '惊讶' },
  { k: 'sad', icon: '😢', name: '伤心' },
]
function setBoneFace(k) {
  boneFace.value = k
  if (!boneSk) return
  const hs = boneSk.slots.find((s) => s.name === 'head')
  if (hs) {
    hs.src = BONE_FACES[k] || BONE_FACES.normal
    loadBoneImgs()
    drawBonePose(animState.value || {})
  }
}
const boneCanvasEl = ref(null)
const boneViewEl = ref(null)
const boneImgs = {}
let boneSk = null
const selBone = ref('')
let dragBone = null
function loadBoneImgs() {
  const slots = boneSk ? boneSk.slots : GIRL_BONE_DEF.slots
  for (const slot of slots) {
    if (!boneImgs[slot.src]) {
      const im = new Image()
      im.onload = () => { if (boneOn.value) syncDesigner() }
      im.src = slot.src
      boneImgs[slot.src] = im
    }
  }
}
function toggleBone() {
  boneOn.value = !boneOn.value
  if (boneOn.value) {
    designerOn.value = true
    try {
      boneSk = buildSkeleton(GIRL_BONE_DEF)
    } catch (e) { console.error('[RIG] buildSkeleton FAIL', e) }
    loadBoneImgs()
  }
  curPose.value = blankPose()
  tracks.value = emptyTracks()
  action.value = { ...RIG_ACTIONS[0] }
  designMode.value = 'static'
  stop()
  syncDesigner()
  if (boneOn.value) setTimeout(() => syncDesigner(), 600)
}
// 骨骼模式绘制：applyPose（本地姿势）→ 世界矩阵（Spine 数学）→ slot 图渲染 → 骨骼可视化
function drawBonePose(st) {
  if (!boneSk) return
  // 人物预览框：只渲染贴图（成品形象，无骨骼线框）
  const cv = boneCanvasEl.value
  if (cv) {
    const ctx = cv.getContext('2d')
    ctx.clearRect(0, 0, 512, 640)
    resetPose(boneSk)
    applyPose(boneSk, st || {})
    updateWorld(boneSk, boneSk.skeleton)
    rigRender(ctx, boneSk, boneImgs)
  }
  // 骨骼预览框：只画线框（关节+骨线+名称+选中高亮）
  const bv = boneViewEl.value
  if (bv) {
    const c2 = bv.getContext('2d')
    c2.clearRect(0, 0, 512, 640)
    resetPose(boneSk)
    applyPose(boneSk, st || {})
    updateWorld(boneSk, boneSk.skeleton)
    drawBones(c2, boneSk, { selected: selBone.value, showName: true, labels: RIG_BONE_LABELS })
  }
}
// ---- V3：骨骼树 / 选中属性条（所见即所得微调，画布与树双向同步） ----
const BONE_COLORS = { body:'#e05d5d', head:'#f2b04c', arm_l_upper:'#7c5cff', arm_l_lower:'#7c5cff', arm_l_hand:'#7c5cff', arm_r_upper:'#3fa9f5', arm_r_lower:'#3fa9f5', arm_r_hand:'#3fa9f5', leg_l_upper:'#45c48c', leg_l_lower:'#45c48c', leg_l_foot:'#45c48c', leg_r_upper:'#45c48c', leg_r_lower:'#45c48c', leg_r_foot:'#45c48c' }
function boneColor(id) { return BONE_COLORS[id] || '#7c5cff' }
function boneLabel(id) { const b = BONE_TREE.find((x) => x.id === id); return b ? b.label : id }
function selectBoneByName(id) { selBone.value = id; drawBonePose(animState.value || {}) }
function selBoneVal(key) {
  if (!selBone.value) return 0
  if (designMode.value === 'static') return (curPose.value[selBone.value] || {})[key] || 0
  const kf = (tracks.value[selBone.value] || []).find((k) => k.frame === selFrame.value)
  return kf ? (kf[key] || 0) : 0
}
function setSelBoneVal(key, v) {
  if (!selBone.value) return
  if (designMode.value === 'static') {
    curPose.value[selBone.value] = curPose.value[selBone.value] || {}
    curPose.value[selBone.value][key] = v
    animState.value = evalDesigner(0)
  } else {
    const kf = ensureKf(selBone.value, selFrame.value)
    kf[key] = v
    animState.value = evalDesigner(currentFrame.value)
  }
  drawBonePose(animState.value)
}
function resetSelBone() {
  if (!selBone.value) return
  if (designMode.value === 'static') {
    const p = curPose.value[selBone.value] || {}
    p.rotation = 0
    if (selBone.value === 'body') { p.dy = 0; p.dx = 0 }
    curPose.value[selBone.value] = p
    animState.value = evalDesigner(0)
  } else {
    const kf = ensureKf(selBone.value, selFrame.value)
    kf.rotation = 0
    if (selBone.value === 'body') { kf.dy = 0; kf.dx = 0 }
    animState.value = evalDesigner(currentFrame.value)
  }
  drawBonePose(animState.value)
}
// FK 拖拽：按下拾取骨骼 → 拖动旋转（所见即所得，同步设计器数值）
function onBoneDown(ev) {
  if (!boneOn.value || !boneSk || dragBone) return
  const cv = ev.currentTarget || boneViewEl.value || boneCanvasEl.value
  if (!cv) return
  const rect = cv.getBoundingClientRect()
  const px = (ev.clientX - rect.left) * (512 / rect.width)
  const py = (ev.clientY - rect.top) * (640 / rect.height)
  const b = pickBone(boneSk, px, py)
  if (!b) return
  selBone.value = b.name
  dragBone = b
  drawBonePose(animState.value || {})
  window.addEventListener('pointermove', onBoneMove)
  window.addEventListener('pointerup', onBoneUp)
  ev.preventDefault()
}
function onBoneMove(ev) {
  if (!dragBone || !boneSk) return
  const cv = boneCanvasEl.value
  if (!cv) return
  const rect = cv.getBoundingClientRect()
  const px = (ev.clientX - rect.left) * (512 / rect.width)
  const py = (ev.clientY - rect.top) * (640 / rect.height)
  fkDrag(boneSk, dragBone, px, py)
  const v = { rotation: Math.round(dragBone.rotation) }
  if (dragBone.name === 'body' || dragBone.name === 'root') {
    v.dy = Math.round(dragBone.y - dragBone.base.y)
  }
  if (designMode.value === 'static') {
    curPose.value[dragBone.name] = curPose.value[dragBone.name] || {}
    curPose.value[dragBone.name].rotation = v.rotation
    if (v.dy !== undefined) curPose.value[dragBone.name].dy = v.dy
  } else {
    const kf = ensureKf(dragBone.name, selFrame.value)
    kf.rotation = v.rotation
    if (v.dy !== undefined) kf.dy = v.dy
  }
  animState.value = evalDesigner(designMode.value === 'static' ? 0 : currentFrame.value)
  drawBonePose(animState.value)
}
function onBoneUp() {
  dragBone = null
  window.removeEventListener('pointermove', onBoneMove)
  window.removeEventListener('pointerup', onBoneUp)
}
// 原生绑定双保险（Vue @pointerdown 在生产构建/合成事件下可能不触发）
function bindBoneEvents() {
  const bv = boneViewEl.value
  if (!bv) return
  if (!bv.__boneBound) {
    bv.__boneBound = true
    bv.addEventListener('pointerdown', onBoneDown)
  }
}
watch(boneOn, (v) => { if (v) nextTick(bindBoneEvents) })
function setDesignMode(m) {
  designMode.value = m
  designerOn.value = true
  if (m === 'dynamic') {
    if (!tracks.value || !Object.keys(tracks.value).length) tracks.value = emptyTracks()
    selFrame.value = Math.max(0, Math.min(selFrame.value, durationFrames.value - 1))
  }
  stop()
  syncDesigner()
}
function toggleDesigner() {
  designerOn.value = !designerOn.value
  if (designerOn.value) syncDesigner()
  else stop()
}
// 删除整个帧列（所有部位同 frame 的关键帧一起删）
function delKeyAt(frame) {
  for (const p of activeParts.value) {
    const kfs = tracks.value[p]
    const idx = kfs.findIndex((k) => k.frame === frame)
    if (idx >= 0) kfs.splice(idx, 1)
  }
  if (selFrame.value === frame) selFrame.value = allFrames.value.length ? allFrames.value[0] : 0
  syncDesigner()
}
function resetDesigner() {
  stop()
  currentFrame.value = 0
  animState.value = evalDesigner(0)
  syncDesigner()
}
// 模板载入：t 秒 → frame=round(t*24)
function loadToDesigner(a) {
  designerOn.value = true
  if (a.mode === 'static') {
    designMode.value = 'static'
    curPose.value = {}
    for (const k of Object.keys(a.pose || {})) curPose.value[k] = { ...a.pose[k] }
    action.value = { ...a }
    stop()
    syncDesigner()
    return
  }
  designMode.value = 'dynamic'
  const tr = emptyTracks()
  const src = a.tracks || {}
  for (const p of Object.keys(src)) {
    if (!activeParts.value.includes(p)) continue
    for (const k of (src[p] || [])) {
      tr[p].push({ frame: Math.round((k.t || 0) * FPS), rotation: k.rotation || 0, dy: k.dy || 0, easing: 'linear' })
    }
  }
  tracks.value = tr
  selFrame.value = 0
  currentFrame.value = 0
  action.value = { ...a }
  stop()
  syncDesigner()
}
// ---- 时间轴交互 ----
const timelineWidth = computed(() => TL_LABEL_W + durationFrames.value * zoomPx.value)
function frameToX(frame) { return frame * zoomPx.value }
function rulerTicks() {
  const step = zoomPx.value >= 32 ? 48 : (zoomPx.value >= 24 ? 24 : 12)
  const ticks = []
  const total = durationFrames.value
  for (let f = 0; f <= total; f += step) ticks.push({ frame: f, sec: (f / FPS).toFixed(1) })
  return ticks
}
function seekFromEvent(ev) {
  const rect = ev.currentTarget.getBoundingClientRect()
  let fr = Math.round((ev.clientX - rect.left) / zoomPx.value)
  fr = Math.max(0, Math.min(fr, durationFrames.value - 1))
  currentFrame.value = fr
  animState.value = evalDesigner(fr)
}
function selKey(p, kf) {
  selFrame.value = kf.frame
  currentFrame.value = kf.frame
  animState.value = evalDesigner(kf.frame)
}
function addKeyAtPos(p, ev) {
  const rect = ev.currentTarget.getBoundingClientRect()
  let fr = Math.round((ev.clientX - rect.left) / zoomPx.value)
  fr = Math.max(0, Math.min(fr, durationFrames.value - 1))
  if (!kfAt(p, fr)) {
    const cur = evalDesigner(fr)[p] || {}
    tracks.value[p].push({ frame: fr, rotation: Math.round(cur.rotation || 0), dy: Math.round(cur.dy || 0), easing: 'linear' })
    tracks.value[p].sort((a, b) => a.frame - b.frame)
  }
  selFrame.value = fr
  currentFrame.value = fr
  animState.value = evalDesigner(fr)
}
let keyDrag = null
function startDragKey(p, kf, ev) {
  ev.stopPropagation(); ev.preventDefault()
  keyDrag = { p, oldFrame: kf.frame, startX: ev.clientX }
  window.addEventListener('mousemove', onKeyDragMove)
  window.addEventListener('mouseup', onKeyDragUp)
}
function onKeyDragMove(ev) {
  if (!keyDrag) return
  const kfs = tracks.value[keyDrag.p]
  const sorted = [...kfs].sort((a, b) => a.frame - b.frame)
  const idx = sorted.findIndex((k) => k.frame === keyDrag.oldFrame)
  const prevF = idx > 0 ? sorted[idx - 1].frame : -1
  const nextF = idx < sorted.length - 1 ? sorted[idx + 1].frame : durationFrames.value
  let nf = keyDrag.oldFrame + Math.round((ev.clientX - keyDrag.startX) / zoomPx.value)
  nf = Math.max(prevF + 1, Math.min(nf, nextF - 1, durationFrames.value - 1))
  nf = Math.max(0, nf)
  const kf = kfs.find((k) => k.frame === keyDrag.oldFrame)
  if (kf) { kf.frame = nf; kfs.sort((a, b) => a.frame - b.frame) }
  currentFrame.value = nf
  animState.value = evalDesigner(nf)
}
function onKeyDragUp() {
  keyDrag = null
  window.removeEventListener('mousemove', onKeyDragMove)
  window.removeEventListener('mouseup', onKeyDragUp)
  syncDesigner()
}
function openKfMenu(p, kf, ev) {
  ev.preventDefault()
  kfMenu.value = { x: ev.clientX, y: ev.clientY, part: p, frame: kf.frame }
}
function closeKfMenu() { kfMenu.value = null }
function kfCopyNext() {
  if (!kfMenu.value) return
  const { part, frame } = kfMenu.value
  const kfs = tracks.value[part]
  const src = kfs.find((k) => k.frame === frame)
  if (src) {
    let nf = frame + 1
    while (kfs.some((k) => k.frame === nf)) nf++
    kfs.push({ frame: nf, rotation: src.rotation, dy: src.dy, easing: src.easing || 'linear' })
    kfs.sort((a, b) => a.frame - b.frame)
  }
  kfMenu.value = null
  syncDesigner()
}
function kfDelCtx() {
  if (!kfMenu.value) return
  delKeyAt(kfMenu.value.frame)
  kfMenu.value = null
}
// ---- 舞台直接拖拽（所见即所得）----
let stageDrag = null
function onLayerDown(slot, ev) {
  if (!designerOn.value || boneOn.value || !activeParts.value.includes(slot)) return
  const stage = freeStageEl.value
  if (!stage) return
  const rect = stage.getBoundingClientRect()
  const a = partAnchor(slot)
  if (designMode.value === 'dynamic') currentFrame.value = selFrame.value
  const st = evalDesigner(designMode.value === 'static' ? 0 : selFrame.value)[slot] || {}
  stageDrag = { slot, startCX: ev.clientX, startCY: ev.clientY, startRot: st.rotation || 0, startDy: st.dy || 0,
    ax: rect.left + (a.x / 512) * rect.width, ay: rect.top + (a.y / 640) * rect.height }
  window.addEventListener('mousemove', onLayerMove)
  window.addEventListener('mouseup', onLayerUp)
  ev.preventDefault()
  ev.stopPropagation()
}
function onLayerMove(ev) {
  if (!stageDrag) return
  const { slot, startCX, startCY, startRot, startDy, ax, ay } = stageDrag
  if (slot === 'body') {
    writeStageEdit(slot, 'dy', Math.round(startDy + (ev.clientY - startCY)))
  } else {
    const ang = Math.atan2(ev.clientY - ay, ev.clientX - ax) * 180 / Math.PI
    const startAng = Math.atan2(startCY - ay, startCX - ax) * 180 / Math.PI
    writeStageEdit(slot, 'rotation', Math.round(startRot + (ang - startAng)))
  }
}
function writeStageEdit(part, k, v) {
  if (designMode.value === 'static') {
    curPose.value[part] = curPose.value[part] || {}
    curPose.value[part][k] = v
  } else {
    ensureKf(part, selFrame.value)[k] = v
    currentFrame.value = selFrame.value
  }
  animState.value = evalDesigner(designMode.value === 'static' ? 0 : currentFrame.value)
}
function onLayerUp() {
  stageDrag = null
  window.removeEventListener('mousemove', onLayerMove)
  window.removeEventListener('mouseup', onLayerUp)
}
// ---- 保存 / 加载 / 删除 / 迁移 ----
function saveModV2() {
  const base = (modName.value || '').trim() || ('动作' + (v2Mods.items.length + 1))
  let finalName = base, n = 2
  while (v2Mods.items.some((m) => m.name === finalName && m.type === designMode.value)) { finalName = base + '(' + n + ')'; n++ }
  const mod = { id: 'am_' + Date.now(), name: finalName, type: designMode.value, createdAt: Date.now() }
  if (designMode.value === 'static') {
    mod.pose = clonePose(curPose.value)
  } else {
    mod.loop = true
    mod.fps = FPS
    mod.durationFrames = durationFrames.value
    mod.tracks = JSON.parse(JSON.stringify(tracks.value))
  }
  v2Mods.items.push(mod)
  loadedModId.value = mod.id
  modName.value = ''
  savedTip.value = `已保存${designMode.value === 'static' ? '静态' : '动态'}动作模组「${finalName}」`
  setTimeout(() => (savedTip.value = ''), 3000)
}
function modsOf(tp) { return v2Mods.items.filter((m) => m.type === tp) }
function loadModV2(m) {
  designerOn.value = true
  loadedModId.value = m.id
  if (m.type === 'static') {
    designMode.value = 'static'
    curPose.value = clonePose(m.pose || blankPose())
  } else {
    designMode.value = 'dynamic'
    tracks.value = JSON.parse(JSON.stringify(m.tracks || emptyTracks()))
    selFrame.value = 0
    currentFrame.value = 0
  }
  stop()
  syncDesigner()
}
async function delModV2(tp, i) {
  const m = modsOf(tp)[i]
  if (!m) return
  const ok = await useConfirm().open({ title: '删除动作模组', message: `确定删除「${m.name}」？此操作不可撤销。`, danger: true, confirmText: '删除' })
  if (!ok) return
  const idx = v2Mods.items.findIndex((x) => x.id === m.id)
  if (idx >= 0) v2Mods.items.splice(idx, 1)
  if (loadedModId.value === m.id) loadedModId.value = ''
}
// 迁移旧 key（一次性：新 key 有数据即跳过；旧 key 保留不删）
function migrateOldMods() {
  if (v2Mods.items.length) return
  let old = null
  try { old = JSON.parse(localStorage.getItem('shadiao_action_mods') || 'null') } catch (e) { /* ignore */ }
  const items = (old && old.items) || []
  if (!items.length) return
  for (const it of items) {
    const mod = { id: it.id || ('am_' + Date.now() + Math.random()), name: it.name || '迁移动作', type: it.type === 'dynamic' ? 'dynamic' : 'static', createdAt: it.createdAt || Date.now() }
    if (mod.type === 'static' || it.pose) {
      mod.pose = clonePose(it.pose || blankPose())
    } else {
      const tr = emptyTracks()
      for (const f of (it.frames || [])) {
        const fr = Math.round((f.t || 0) * FPS)
        for (const p of activeParts.value) {
          const pv = (f.pose || {})[p] || {}
          tr[p].push({ frame: fr, rotation: pv.rotation || 0, dy: pv.dy || 0, easing: 'linear' })
        }
      }
      for (const p of activeParts.value) tr[p].sort((a, b) => a.frame - b.frame)
      mod.tracks = tr
      mod.loop = true; mod.fps = FPS
      let mx = 0
      for (const p of activeParts.value) { const k = tr[p]; if (k.length) mx = Math.max(mx, k[k.length - 1].frame) }
      mod.durationFrames = Math.max(1, mx + 1)
    }
    v2Mods.items.push(mod)
  }
}

// ---- 口型三态（§8.3）----
const mouthImg = computed(() => {
  // 真实头自带嘴部表情（原片抠图）→ 不叠 SVG 口型
  if (isRealHead(freeParts.value.head)) return ''
  if (mouthState.value === 'half') return 'shadiao-assets/role/parts/mouth_half.svg'
  if (mouthState.value === 'open') return 'shadiao-assets/role/parts/mouth_open.svg'
  return ''
})
function setMouth(v) {
  stopMouthAuto()
  mouthState.value = v
}
function toggleMouthAuto() {
  if (mouthAuto.value) { stopMouthAuto(); return }
  mouthAuto.value = true
  mouthIdx = 0
  const chars = mouthLine.value.replace(/\s/g, '')
  mouthTimer = setInterval(() => {
    if (mouthIdx >= chars.length) { stopMouthAuto(); return }
    mouthState.value = mouthIdx % 2 === 0 ? 'half' : 'open'
    mouthIdx++
  }, 140)
}
function stopMouthAuto() {
  mouthAuto.value = false
  if (mouthTimer) { clearInterval(mouthTimer); mouthTimer = 0 }
  mouthState.value = 'closed'
}

// ---- 女性Q版角色库（成片抠图整身立绘）----
const chibiPick = ref('')
// ---- 部位级拼装（p-lux 分层：backhair→cloth→head→eye→mouth 叠放）----
const chibiLayers = ref({})
const chibiEye = ref('')
const chibiMouth = ref('')
const hasLayers = computed(() => !!chibiLayers.value.head)
const chibiRoleKey = computed(() => {
  const f = chibiLayers.value.head || ''
  const m = f.match(/chibi_parts\/(\w+)_head\.png/)
  return m ? m[1] : ''
})
// 跨角色换装选项（其余角色同部位）
const chibiPartsBy = (part) => CHIBI_PARTS.filter((p) => p.part === part)
const chibiCrossParts = computed(() => ({
  head: chibiPartsBy('head'),
  backhair: chibiPartsBy('backhair'),
  cloth: chibiPartsBy('cloth'),
}))
const chibiEyeOptions = computed(() => {
  if (!chibiRoleKey.value) return []
  return CHIBI_EYES.filter((e) => e.role === chibiRoleKey.value)
})
const chibiMouthOptions = computed(() => {
  if (!chibiRoleKey.value) return []
  return CHIBI_MOUTHS.filter((m) => m.role === chibiRoleKey.value)
})
const chibiVoiceOptions = computed(() => {
  if (!chibiRoleKey.value) return []
  return CHIBI_VOICES.filter((v) => v.role === chibiRoleKey.value)
})
const CHIBI_KEYMAP = { chibi_maki: 'maki', chibi_moca: 'moca', chibi_syuo: 'syuo', chibi_ririse: 'ririse', chibi_akane: 'akane' }
function initChibiLayers(id) {
  const rk = CHIBI_KEYMAP[id]
  if (!rk) { chibiLayers.value = {}; chibiEye.value = ''; chibiMouth.value = ''; return }
  chibiLayers.value = {
    backhair: `shadiao-assets/chibi_parts/${rk}_backhair.png`,
    cloth: `shadiao-assets/chibi_parts/${rk}_cloth.png`,
    head: `shadiao-assets/chibi_parts/${rk}_head.png`,
    eye: `shadiao-assets/chibi_parts/${rk}_eye_0.png`,
    mouth: `shadiao-assets/chibi_parts/${rk}_mouth_0.png`,
  }
  chibiEye.value = chibiLayers.value.eye
  chibiMouth.value = chibiLayers.value.mouth
}
const chibiExp = ref('')
const chibiTf = ref({ dx: 0, dy: 0, scale: 1, rot: 0 })
const chibiCur = computed(() => CHIBI_FEMALES.find((c) => c.id === chibiPick.value) || null)
const chibiSrc = computed(() => chibiExp.value || (chibiCur.value ? chibiCur.value.expressions[0].file : ''))
const chibiStyle = computed(() => {
  const tf = chibiTf.value || {}
  const st = animState.value || {}
  // 动作叠加：取 body/head 的整体 rotation/dy，让④动作按钮对整身立绘生效
  const aRot = (st.body && st.body.rotation) || (st.head && st.head.rotation) || 0
  const aDy = (st.body && st.body.dy) || 0
  const aDx = (st.body && st.body.dx) || 0
  const rot = ((tf.rot || 0) + aRot) % 360
  const dx = (tf.dx || 0) + aDx
  const dy = (tf.dy || 0) + aDy
  return {
    width: '100%', height: '100%',
    transform: `translate(${dx}px, ${dy}px) scale(${tf.scale || 1}) rotate(${rot}deg)`,
    transformOrigin: '50% 50%',
    cursor: 'move',
  }
})
// ---- 部位级动作：头部独立旋转（脖子为轴）、身体整身弹跳、眼口跟随 ----
function chibiLayerStyle(part) {
  const tf = chibiTf.value || {}
  const st = animState.value || {}
  const body = st.body || {}
  const head = st.head || {}
  const dx = (tf.dx || 0) + (body.dx || 0)
  const dy = (tf.dy || 0) + (body.dy || 0)
  const sc = tf.scale || 1
  const baseRot = tf.rot || 0
  if (part === 'head' || part === 'backhair') {
    const hr = (baseRot + (head.rotation || 0)) % 360
    return { width: '100%', height: '100%', transform: `translate(${dx}px, ${dy}px) scale(${sc}) rotate(${hr}deg)`, transformOrigin: '50% 92%' }
  }
  return { width: '100%', height: '100%', transform: `translate(${dx}px, ${dy}px) scale(${sc}) rotate(${baseRot}deg)`, transformOrigin: '50% 50%' }
}
// ---- 表情轮播演示：眼睛 6 + 口型 8 自动切换 ----
const expDemo = ref(false)
let expTimer = 0
let expIdx = 0
function toggleExpDemo() {
  if (expDemo.value) { stopExpDemo(); return }
  if (!chibiPick.value || !chibiEyeOptions.value.length) return
  expDemo.value = true
  expIdx = 0
  chibiEye.value = chibiLayers.value.eye
  chibiMouth.value = chibiLayers.value.mouth
  expTimer = setInterval(() => {
    if (!chibiPick.value) { stopExpDemo(); return }
    const eyes = chibiEyeOptions.value || []
    const mouths = chibiMouthOptions.value || []
    const total = eyes.length + mouths.length
    if (!total) { stopExpDemo(); return }
    if (expIdx < eyes.length) chibiEye.value = eyes[expIdx].file
    else chibiMouth.value = mouths[expIdx - eyes.length].file
    expIdx = (expIdx + 1) % total
  }, 420)
}
function stopExpDemo() {
  expDemo.value = false
  if (expTimer) { clearInterval(expTimer); expTimer = 0 }
}
// ---- 说话口型动画（リップシンク 6 帧循环）----
const speakDemo = ref(false)
let speakTimer = 0
let speakIdx = 0
function toggleSpeakDemo() {
  if (speakDemo.value) { stopSpeakDemo(); return }
  if (!chibiPick.value || !chibiVoiceOptions.value.length) return
  speakDemo.value = true
  speakIdx = 0
  speakTimer = setInterval(() => {
    if (!chibiPick.value) { stopSpeakDemo(); return }
    const vs = chibiVoiceOptions.value || []
    if (!vs.length) { stopSpeakDemo(); return }
    chibiMouth.value = vs[speakIdx].file
    speakIdx = (speakIdx + 1) % vs.length
  }, 130)
}
function stopSpeakDemo() {
  speakDemo.value = false
  if (speakTimer) { clearInterval(speakTimer); speakTimer = 0 }
  if (chibiPick.value) chibiMouth.value = chibiLayers.value.mouth
}
let chibiDrag = null
function onStageDown(e) {
  if (!chibiPick.value || !chibiSrc.value) return
  chibiDrag = { x: e.clientX, y: e.clientY, dx: chibiTf.value.dx || 0, dy: chibiTf.value.dy || 0 }
  window.addEventListener('mousemove', onStageMove)
  window.addEventListener('mouseup', onStageUp)
  e.preventDefault()
}
function onStageMove(e) {
  if (!chibiDrag) return
  chibiTf.value.dx = chibiDrag.dx + (e.clientX - chibiDrag.x)
  chibiTf.value.dy = chibiDrag.dy + (e.clientY - chibiDrag.y)
}
function onStageUp() {
  chibiDrag = null
  window.removeEventListener('mousemove', onStageMove)
  window.removeEventListener('mouseup', onStageUp)
}
function pickChibi(id) {
  stopExpDemo()
  stopSpeakDemo()
  chibiPick.value = chibiPick.value === id ? '' : id
  const c = CHIBI_FEMALES.find((x) => x.id === chibiPick.value)
  chibiExp.value = c ? c.expressions[0].file : ''
  initChibiLayers(chibiPick.value)
  chibiTf.value = { dx: 0, dy: 0, scale: 1, rot: 0 }
  stop()
}
function chibiMove(dx, dy) { chibiTf.value.dx = (chibiTf.value.dx || 0) + dx; chibiTf.value.dy = (chibiTf.value.dy || 0) + dy }
function chibiScale(d) { chibiTf.value.scale = Math.max(0.3, Math.min(2.5, (chibiTf.value.scale || 1) + d)) }
function chibiRot(d) { chibiTf.value.rot = ((chibiTf.value.rot || 0) + d) % 360 }
function chibiReset() { chibiTf.value = { dx: 0, dy: 0, scale: 1, rot: 0 } }

// ---- 保存（原有） ----
function rigName() {
  if (chibiPick.value) {
    const c = CHIBI_FEMALES.find((x) => x.id === chibiPick.value)
    return (c ? c.name : 'Q版角色') + '·拼装'
  }
  return (baseAsset.value ? baseAsset.value.name : '角色') + '·拼装' + (wdPick.value.coat ? '·换装' : '')
}
function saveRig() {
  const cfg = {
    id: 'rig_' + Date.now(),
    name: rigName(),
    baseId: baseId.value,
    parts: Object.fromEntries(PART_ORDER.map((p) => [p, partsOn.value[p] === false ? null : partSrc(p)])),
    wardrobe: { ...wdPick.value },
    action: action.value.name,
    anchor: baseAsset.value ? Object.fromEntries(baseAsset.value.parts.map((p) => [p.part, p.anchor])) : {},
    chibi: chibiPick.value
      ? {
          pick: chibiPick.value,
          layers: { ...chibiLayers.value },
          eye: chibiEye.value,
          mouth: chibiMouth.value,
          tf: { ...chibiTf.value },
        }
      : null,
  }
  const rigs = usePersistedState('shadiao_rigs', { items: [] })
  rigs.items.push(cfg)
  savedTip.value = `已保存「${cfg.name}」(${cfg.id}) → 可复制 @${cfg.name} 到分镜`
  setTimeout(() => (savedTip.value = ''), 4000)
}
function saveScene() {
  const cfg = {
    id: 'scn_' + Date.now(),
    name: (sceneAsset.value ? sceneAsset.value.name : '场景') + '·动效',
    baseId: sceneSel.value,
    layersOn: { ...layersOn.value },
  }
  const scenes = usePersistedState('shadiao_scene_cfgs', { items: [] })
  scenes.items.push(cfg)
  savedTip.value = `已保存「${cfg.name}」(${cfg.id}) → 可复制 @${cfg.name} 到分镜`
  setTimeout(() => (savedTip.value = ''), 4000)
}
async function copyRef() {
  const ok = await copyText('@' + (mode.value === 'role' ? rigName() : ((sceneAsset.value ? sceneAsset.value.name : '场景') + '·动效')))
  savedTip.value = ok ? '已复制 @引用' : '复制失败'
  setTimeout(() => (savedTip.value = ''), 3000)
}

function onBaseChange() {
  partsOn.value = {}
  wdPick.value = {}
  action.value = { ...ACTIONS[0], label: ACTIONS[0].label }
  stop()
}
function setMode(m) { mode.value = m; stop() }

onMounted(() => {
  // 一次性迁移旧动作模组（v1 → v2 关键帧轨道）
  migrateOldMods()
  window.addEventListener('click', closeKfMenu)
  // 默认载入古风少女骨架（所见即所得开箱即有）
  loadPreset('bone_girl')
  // 自动恢复最近保存的 Q 版拼装角色（保存过则回到上次拼装现场）
  try {
    const rigs = usePersistedState('shadiao_rigs', { items: [] })
    const last = rigs.items[rigs.items.length - 1]
    if (last && last.chibi && last.chibi.pick) {
      const c = CHIBI_FEMALES.find((x) => x.id === last.chibi.pick)
      if (c) {
        chibiPick.value = c.id
        chibiExp.value = c.expressions[0] ? c.expressions[0].file : ''
        chibiLayers.value = { ...(last.chibi.layers || {}) }
        chibiEye.value = last.chibi.eye || chibiLayers.value.eye || ''
        chibiMouth.value = last.chibi.mouth || chibiLayers.value.mouth || ''
        chibiTf.value = { dx: 0, dy: 0, scale: 1, rot: 0, ...(last.chibi.tf || {}) }
      }
    }
  } catch (e) { /* 恢复失败不阻断 */ }
  if (baseId.value && baseAsset.value) animState.value = evalAction(0, 2, action.value.tracks, action.value.fx)
})
onBeforeUnmount(() => { if (timerId) clearInterval(timerId); if (mouthTimer) clearInterval(mouthTimer); window.removeEventListener('click', closeKfMenu) })
</script>

<style scoped>
.sd-rigger { padding: 2px 0; }
.sd-rg-head { display: flex; align-items: center; gap: 10px; margin-bottom: 10px; flex-wrap: wrap; }
.sd-rg-title { font-size: 15px; font-weight: 600; color: var(--txt, #222); }
.sd-rg-note { font-size: 12px; color: #8a90a0; }
.sd-rg-mode { display: flex; gap: 6px; }
.sd-rg-mode button { border: 1px solid #e4e7ed; background: #fff; color: #333; border-radius: 14px; padding: 4px 12px; font-size: 12px; cursor: pointer; }
.sd-rg-mode button.on { background: #7c5cff; border-color: #7c5cff; color: #fff; }
.sd-rg-layout { display: flex; gap: 18px; align-items: flex-start; flex-wrap: wrap; }
.sd-rg-free { flex-direction: column; align-items: stretch; }
.sd-rg-toolbar { display: flex; align-items: center; gap: 6px; padding: 6px 10px; background: var(--card, #fff); border: 1px solid var(--border, #e4e7ed); border-radius: 10px; flex-wrap: nowrap; overflow-x: auto; }
.sd-rg-tb-btn { border: 1px solid #e4e7ed; background: #fafbfc; color: #333; border-radius: 8px; padding: 4px 10px; font-size: 12px; cursor: pointer; white-space: nowrap; }
.sd-rg-tb-btn.on { background: #7c5cff; border-color: #7c5cff; color: #fff; }
.sd-rg-tb-btn.primary { background: #7c5cff; border-color: #7c5cff; color: #fff; }
.sd-rg-tb-face { padding: 4px 7px; }
.sd-rg-tb-sel { border: 1px solid #e4e7ed; border-radius: 8px; padding: 4px 6px; font-size: 12px; background: #fafbfc; color: #333; }
.sd-rg-tb-lbl { font-size: 11px; color: #8a90a0; }
.sd-rg-tb-sep { width: 1px; height: 18px; background: #e4e7ed; margin: 0 4px; }
.sd-rg-main { display: flex; flex-direction: column; gap: 10px; flex: 1 1 auto; min-width: 0; }
.sd-rg-stage-empty { position: absolute; inset: 0; display: flex; align-items: center; justify-content: center; color: #b8bdc7; font-size: 13px; letter-spacing: 1px; pointer-events: none; z-index: 5; }
.sd-rg-under { display: flex; flex-direction: column; gap: 8px; }
.sd-rg-slots-strip { display: flex; flex-direction: column; gap: 6px; max-height: 200px; overflow-y: auto; }
.sd-rg-designstrip { display: flex; align-items: center; gap: 6px; flex-wrap: nowrap; overflow-x: auto; padding-bottom: 4px; }
.sd-rg-tlbar { border: 1px solid var(--border, #e4e7ed); border-radius: 10px; background: var(--card, #fff); padding: 8px; }
.sd-rg-tl-controls { display: flex; align-items: center; gap: 8px; margin-bottom: 6px; flex-wrap: nowrap; overflow-x: auto; }
.sd-rg-panel { flex: 0 0 330px; min-width: 300px; max-width: 360px; display: flex; flex-direction: column; gap: 12px; }
.sd-rg-bone-note { font-size: 11px; color: #7c5cff; background: rgba(124,92,255,.08); border: 1px solid rgba(124,92,255,.2); border-radius: 8px; padding: 6px 10px; margin-bottom: 8px; }
.sd-rg-sec { background: var(--card, #fff); border: 1px solid var(--border, #e4e7ed); border-radius: 10px; padding: 10px 12px; }
.sd-rg-sec-t { font-size: 12px; font-weight: 600; color: #5c6370; margin-bottom: 8px; }
.sd-rg-hint { font-size: 11px; color: #8a90a0; margin-top: 6px; }
.sd-rg-select { width: 100%; }
.sd-rg-slots { display: grid; grid-template-columns: repeat(3, 1fr); gap: 8px; }
.sd-rg-slot { position: relative; border: 1px solid #e4e7ed; border-radius: 8px; padding: 6px; text-align: center; cursor: pointer; background: #fafbfc; }
.sd-rg-slot.on { border-color: #7c5cff; box-shadow: 0 0 0 1px #7c5cff; }
.sd-rg-slot-img { width: 100%; height: 72px; object-fit: contain; background: repeating-conic-gradient(#eee 0% 25%, #fff 0% 50%) 50%/12px 12px; border-radius: 4px; }
.sd-rg-slot-nm { font-size: 11px; color: #444; margin-top: 4px; }
.sd-rg-slot-eye { position: absolute; top: 2px; right: 4px; font-size: 13px; }
.sd-rg-wd-row { display: flex; align-items: center; gap: 8px; margin-bottom: 6px; }
.sd-rg-wd-slot { width: 42px; font-size: 12px; color: #5c6370; flex-shrink: 0; }
.sd-rg-wd-items { display: flex; gap: 6px; flex-wrap: wrap; }
.sd-rg-wd-item { border: 1px solid #e4e7ed; border-radius: 6px; padding: 4px; cursor: pointer; text-align: center; background: #fafbfc; }
.sd-rg-wd-item.on { border-color: #7c5cff; box-shadow: 0 0 0 1px #7c5cff; }
.sd-rg-wd-img { width: 40px; height: 48px; object-fit: contain; display: block; }
.sd-rg-wd-item span { font-size: 10px; color: #555; }
.sd-rg-actions { display: flex; flex-wrap: wrap; gap: 6px; margin-bottom: 8px; }
.sd-rg-act { border: 1px solid #e4e7ed; background: #fafbfc; color: #333; border-radius: 16px; padding: 5px 12px; font-size: 12px; cursor: pointer; }
.sd-rg-act.on { border-color: #7c5cff; background: #7c5cff; color: #fff; }
.sd-rg-play { display: flex; gap: 8px; flex-wrap: wrap; }
.sd-rg-btn { border: 1px solid #e4e7ed; background: #fff; color: #333; border-radius: 8px; padding: 6px 12px; font-size: 12px; cursor: pointer; }
.sd-rg-btn.primary { background: #7c5cff; border-color: #7c5cff; color: #fff; }
.sd-rg-saved { margin-top: 8px; font-size: 12px; color: #2e7d32; }
.sd-rg-preview-wrap { flex: 1 1 auto; min-width: 0; position: sticky; top: 8px; align-self: flex-start; }
.sd-rg-stage { max-width: none; }
.sd-rg-dual { gap: 10px; }
.sd-rg-preview { background: var(--card, #fff); border: 1px solid var(--border, #e4e7ed); border-radius: 10px; padding: 12px; }
.sd-rg-stage { position: relative; width: 100%; max-width: 420px; aspect-ratio: 512/640; margin: 0 auto; background: #dfe9f5; border-radius: 8px; overflow: hidden; }
.sd-rg-layer { position: absolute; left: 0; top: 0; width: 100%; height: 100%; object-fit: contain; pointer-events: none; }
.sd-rg-flash { position: absolute; inset: 0; background: #fff; pointer-events: none; }
.sd-rg-shake { position: absolute; inset: 0; background: transparent; pointer-events: none; }
.sd-rg-stage-info { text-align: center; font-size: 11px; color: #8a90a0; margin-top: 8px; }
.sd-rg-empty { flex: 1; padding: 60px 20px; text-align: center; color: #8a90a0; font-size: 13px; border: 1px dashed #d0d5e0; border-radius: 10px; }
.sd-rg-layers { display: flex; flex-direction: column; gap: 6px; }
.sd-rg-layer-row { display: flex; align-items: center; gap: 8px; border: 1px solid #e4e7ed; border-radius: 8px; padding: 6px 8px; cursor: pointer; background: #fafbfc; }
.sd-rg-layer-row.on { border-color: #7c5cff; box-shadow: 0 0 0 1px #7c5cff; }
.sd-rg-layer-thumb { width: 64px; height: 36px; object-fit: cover; border-radius: 4px; background: #eee; }
.sd-rg-layer-nm { font-size: 12px; color: #333; flex: 1; }
.sd-rg-layer-anim { font-size: 10px; color: #8a90a0; }
.sd-rg-scene-stage { position: relative; width: 100%; max-width: 420px; aspect-ratio: 1920/1080; margin: 0 auto; border-radius: 8px; overflow: hidden; background: #000; }
.sd-rg-scene-base { position: absolute; inset: 0; width: 100%; height: 100%; object-fit: cover; }
.sd-rg-scene-layer { position: absolute; inset: 0; width: 100%; height: 100%; object-fit: cover; pointer-events: none; }

/* 自由拼装样式 */
.sd-rg-presets { display: flex; flex-wrap: wrap; gap: 6px; }
.sd-rg-preset { border: 1px solid #e4e7ed; background: #fafbfc; color: #333; border-radius: 16px; padding: 5px 12px; font-size: 12px; cursor: pointer; }
.sd-rg-preset.on { border-color: #7c5cff; background: #7c5cff; color: #fff; }
.sd-rg-slotrow { display: flex; align-items: flex-start; gap: 8px; margin-bottom: 8px; }
.sd-rg-slot-label { width: 58px; font-size: 12px; color: #5c6370; flex-shrink: 0; padding-top: 16px; text-align: right; }
.sd-rg-slot-items { display: flex; gap: 6px; flex-wrap: wrap; flex: 1; }
.sd-rg-slot-item { border: 1px solid #e4e7ed; border-radius: 6px; padding: 4px; cursor: pointer; text-align: center; background: #fafbfc; width: 66px; }
.sd-rg-slot-item.on { border-color: #7c5cff; box-shadow: 0 0 0 1px #7c5cff; background: #f3efff; }
.sd-rg-slot-item.off { opacity: 0.82; }
.sd-rg-slot-img2 { width: 58px; height: 58px; object-fit: contain; display: block; background: repeating-conic-gradient(#eee 0% 25%, #fff 0% 50%) 50%/10px 10px; border-radius: 4px; }
.sd-rg-slot-itname { font-size: 10px; color: #555; display: block; margin-top: 2px; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; max-width: 58px; }
.sd-rg-slot-empty { font-size: 11px; color: #aaa; padding: 12px; }
.sd-rg-preset-hint { text-align: center; font-size: 11px; color: #7c5cff; margin-top: 8px; }
/* 真实头部库 */
.sd-rg-head-picker { margin-top: 8px; border: 1px solid #e4e7ed; border-radius: 8px; padding: 8px; background: #fafbfc; }
.sd-rg-head-picker-h { display: flex; justify-content: space-between; align-items: center; font-size: 12px; font-weight: 600; color: #5c6370; margin-bottom: 8px; }
.sd-rg-head-grid { display: grid; grid-template-columns: repeat(auto-fill, minmax(76px, 1fr)); gap: 6px; max-height: 420px; overflow-y: auto; }
.sd-rg-head-cell { border: 1px solid #e4e7ed; border-radius: 6px; padding: 4px; cursor: pointer; text-align: center; background: #fff; }
.sd-rg-head-cell.on { border-color: #7c5cff; box-shadow: 0 0 0 1px #7c5cff; background: #f3efff; }
.sd-rg-head-cell img { width: 100%; aspect-ratio: 1; object-fit: contain; display: block; background: repeating-conic-gradient(#eee 0% 25%, #fff 0% 50%) 50%/10px 10px; border-radius: 4px; }
.sd-rg-head-cell span { font-size: 10px; color: #555; display: block; margin-top: 2px; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
.sd-rg-head-pager { display: flex; align-items: center; justify-content: center; gap: 10px; margin-top: 8px; font-size: 12px; color: #5c6370; }
/* 女性Q版角色库 */
.sd-rg-chibi-grid { display: grid; grid-template-columns: repeat(auto-fill, minmax(96px, 1fr)); gap: 8px; }
.sd-rg-chibi-cell { border: 1px solid #e4e7ed; border-radius: 8px; padding: 5px; cursor: pointer; text-align: center; background: #fff; }
.sd-rg-chibi-cell.on { border-color: #7c5cff; box-shadow: 0 0 0 1px #7c5cff; background: #f3efff; }
.sd-rg-chibi-cell img { width: 100%; aspect-ratio: 512/640; object-fit: contain; display: block; background: repeating-conic-gradient(#eee 0% 25%, #fff 0% 50%) 50%/10px 10px; border-radius: 4px; }
.sd-rg-chibi-cell span { font-size: 10px; color: #555; display: block; margin-top: 3px; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
.sd-rg-chibi-cfg { margin-top: 8px; border-top: 1px dashed #e4e7ed; padding-top: 8px; display: flex; flex-direction: column; gap: 8px; }
.sd-rg-chibi-row { display: flex; align-items: center; gap: 8px; }
.sd-rg-chibi { position: absolute; left: 0; top: 0; width: 100%; height: 100%; object-fit: contain; user-select: none; -webkit-user-drag: none; }
/* 双预览框：人物贴图 / 骨骼线框分离 */
.sd-rg-dual { display: flex; gap: 8px; width: 100% }
.sd-rg-dual-box { flex: 1; min-width: 0 }
.sd-rg-dual-t { font-size: 11px; color: #8a90a0; margin-bottom: 4px; text-align: center; letter-spacing: 2px }
.sd-rg-dual-box canvas { width: 100%; height: auto; background: #dfe9f5; border-radius: 6px; display: block }
.sd-rg-boneview { background: #101418 !important }
/* 动作设计器 V3：画布区骨骼树 / 属性条（同屏所见即所得） */
.sd-rg-v3tree { display:flex; flex-wrap:wrap; gap:4px; margin-bottom:6px; padding:5px 8px; background:rgba(124,92,255,.07); border:1px solid rgba(124,92,255,.18); border-radius:10px; align-items:center }
.sd-rg-v3tree-t { font-size:11px; color:#a99; margin-right:4px }
.sd-rg-v3sel { display:flex; align-items:center; gap:6px; margin-top:6px; padding:5px 8px; background:rgba(124,92,255,.08); border:1px solid rgba(124,92,255,.25); border-radius:8px; flex-wrap:wrap }
.sd-rg-v3sel-hint { font-size:11px; color:#888 }
/* 动作设计器 V3：骨骼树 / 选中属性条 / 紧凑 */
.sd-rg-des-sub { color:#888; font-size:11px; margin-left:8px }
.sd-rg-selbone { display:flex; align-items:center; gap:6px; margin-top:6px; padding:5px 8px; background:rgba(124,92,255,.08); border:1px solid rgba(124,92,255,.25); border-radius:8px }
.sd-rg-selbone-nm { font-weight:600; font-size:12px; min-width:64px; display:inline-flex; align-items:center; gap:4px }
.sd-rg-selbone-lbl { color:#888; font-size:11px }
.sd-rg-bonetree { display:flex; flex-wrap:wrap; gap:4px; margin-top:6px; max-height:64px; overflow-y:auto }
.sd-rg-bone-chip { padding:2px 8px; font-size:11px; border-radius:10px; background:rgba(255,255,255,.05); border:1px solid rgba(255,255,255,.08); cursor:pointer; user-select:none; white-space:nowrap }
.sd-rg-bone-chip.child { opacity:.75 }
.sd-rg-bone-chip.on { background:rgba(124,92,255,.22); border-color:#7c5cff; color:#cfc4ff }
.sd-rg-actions { flex-wrap: nowrap; overflow-x: auto; overflow-y: hidden; padding-bottom: 4px; }
/* 动作设计器 v2 */
.sd-rg-design { display: flex; flex-direction: column; gap: 5px; border: 1px solid #eee; border-radius: 8px; padding: 8px; background: #fafbfc; }
.sd-rg-des-head { font-size: 12px; color: #5c6370; margin-bottom: 2px; }
.sd-rg-des-head b { color: #7c5cff; }
.sd-rg-des-row { display: flex; align-items: center; gap: 6px; }
.sd-rg-des-label { width: 78px; font-size: 12px; color: #5c6370; flex-shrink: 0; display: flex; align-items: center; gap: 4px; }
.sd-rg-dot { display: inline-block; width: 8px; height: 8px; border-radius: 50%; flex-shrink: 0; }
.sd-rg-des-slider { flex: 1; min-width: 60px; accent-color: #7c5cff; }
.sd-rg-des-num { width: 52px; border: 1px solid #e4e7ed; border-radius: 6px; padding: 2px 4px; font-size: 12px; text-align: center; }
.sd-rg-des-ease { border: 1px solid #e4e7ed; border-radius: 6px; font-size: 11px; padding: 2px 4px; background: #fff; flex-shrink: 0; }
.sd-rg-des-ease:disabled { opacity: .45; cursor: not-allowed; }
.sd-rg-bone-canvas { position: absolute; inset: 0; width: 100%; height: 100%; }
.sd-rg-layer-drag { pointer-events: auto !important; cursor: grab; }
.sd-rg-layer-drag:active { cursor: grabbing; }
.sd-rg-stage-hint { text-align: center; font-size: 11px; color: #7c5cff; margin-top: 6px; }
/* 全宽时间轴 */
.sd-rg-tl { flex: 1 1 100%; border: 1px solid var(--border,#e4e7ed); border-radius: 10px; padding: 10px 12px; background: var(--card,#fff); }
.sd-rg-tl-tools { display: flex; align-items: center; gap: 8px; flex-wrap: wrap; margin-bottom: 4px; }
.sd-rg-tl-clock { font-size: 12px; color: #5c6370; font-variant-numeric: tabular-nums; }
.sd-rg-tl-zoom { font-size: 11px; color: #888; }
.sd-rg-tl-help { font-size: 11px; color: #8a90a0; margin-bottom: 6px; }
.sd-rg-tl-body { overflow-x: auto; border: 1px solid #eee; border-radius: 8px; background: #fafbfc; max-height: 300px; }
.sd-rg-tl-inner { position: relative; }
.sd-rg-tl-row { display: flex; align-items: stretch; height: 30px; border-bottom: 1px solid #eef0f3; }
.sd-rg-tl-corner { flex-shrink: 0; background: #f0f1f4; border-right: 1px solid #e4e7ed; position: sticky; left: 0; z-index: 3; }
.sd-rg-tl-label { flex-shrink: 0; background: #f0f1f4; border-right: 1px solid #e4e7ed; display: flex; align-items: center; gap: 5px; padding-left: 8px; font-size: 12px; color: #5c6370; position: sticky; left: 0; z-index: 3; }
.sd-rg-tl-ruler { position: relative; flex: 1; height: 30px; cursor: pointer; background: #f3f4f7; min-width: 0; }
.sd-rg-tl-track { position: relative; flex: 1; height: 30px; background: #fff; min-width: 0; }
.sd-rg-tl-track:hover { background: #faf9ff; }
.sd-rg-tl-tick { position: absolute; top: 0; bottom: 0; border-left: 1px solid #e4e7ed; font-size: 9px; color: #999; padding-left: 2px; line-height: 13px; white-space: nowrap; }
.sd-rg-tl-diamond { position: absolute; top: 50%; width: 11px; height: 11px; background: #7c5cff; transform: translate(-50%,-50%) rotate(45deg); cursor: grab; z-index: 2; border: 1px solid #fff; box-shadow: 0 0 0 1px #7c5cff; }
.sd-rg-tl-diamond:hover { transform: translate(-50%,-50%) rotate(45deg) scale(1.25); }
.sd-rg-tl-diamond.on { background: #ffb300; box-shadow: 0 0 0 2px #ffb300; }
.sd-rg-tl-ph { position: absolute; top: 0; bottom: 0; width: 2px; background: #e53935; z-index: 4; pointer-events: none; }
.sd-rg-tl-menu { position: fixed; z-index: 999; background: #fff; border: 1px solid #e4e7ed; border-radius: 8px; box-shadow: 0 6px 24px rgba(0,0,0,.15); padding: 4px; min-width: 130px; }
.sd-rg-tl-mi { padding: 6px 10px; font-size: 12px; cursor: pointer; border-radius: 6px; }
.sd-rg-tl-mi:hover { background: #f3efff; }
.sd-rg-tl-mi.danger { color: #e53935; }
.sd-rg-mods { display: flex; flex-direction: column; gap: 6px; }
.sd-rg-mod-t { font-size: 11px; font-weight: 600; color: #5c6370; }
.sd-rg-mod-list { display: flex; flex-wrap: wrap; gap: 6px; }
.sd-rg-mod-chip { display: inline-flex; align-items: center; gap: 4px; border: 1px solid #e4e7ed; background: #fafbfc; color: #333; border-radius: 12px; padding: 3px 10px; font-size: 11px; cursor: pointer; }
.sd-rg-mod-chip.on { border-color: #7c5cff; background: #f3efff; box-shadow: 0 0 0 1px #7c5cff; }
.sd-rg-mod-del { border: none; background: none; color: #999; cursor: pointer; font-size: 11px; padding: 0 2px; }
.sd-rg-mod-del:hover { color: #e53935; }
</style>
