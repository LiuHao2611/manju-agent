# 读取文件
with open('src/components/QQTaskCenter.vue', 'r', encoding='utf-8') as f:
    content = f.read()

# 修改 parsePlanData 函数，保留所有原始字段
old_code = '''  const items = []
  for (let i = 0; i < data.length; i++) {
    const it = data[i] || {}
    const prompt = String(it['正面提示词'] || it.prompt || '').trim()
    const name = String(it['图片名称'] || it.name || '').trim()
    const w = parseInt(it['宽'] || it.width) || null
    const h = parseInt(it['高'] || it.height) || null
    items.push({
      index: it['序号'] || it.index || (i + 1),
      name, width: w, height: h, prompt,
      valid: !!prompt,
      error: prompt ? '' : '缺 正面提示词',
    })
  }'''

new_code = '''  const items = []
  for (let i = 0; i < data.length; i++) {
    const it = data[i] || {}
    const prompt = String(it['正面提示词'] || it.prompt || '').trim()
    const negativePrompt = String(it['负面提示词'] || it.negative_prompt || '').trim()
    const name = String(it['图片名称'] || it.name || '').trim()
    const w = parseInt(it['宽'] || it.width) || null
    const h = parseInt(it['高'] || it.height) || null
    const ratio = String(it['比例'] || it.ratio || '').trim()
    const size = String(it['尺寸'] || it.size || '').trim()
    items.push({
      index: it['序号'] || it.index || (i + 1),
      name, 
      width: w, 
      height: h, 
      prompt,
      negativePrompt,
      ratio,
      size,
      raw: it,  // 保留原始数据
      valid: !!prompt,
      error: prompt ? '' : '缺 正面提示词',
    })
  }'''

content = content.replace(old_code, new_code)

# 修改 selectSubPlan 函数，把更多字段传过去
old_code2 = '''// 选择子计划，右侧显示详情
function selectSubPlan(item) {
  // 把子计划数据转换成和任务一样的格式，方便右侧显示
  selected.value = {
    seq: item.index,
    job_id: 'subplan_' + item.index,
    state: 'pending',
    prompt: item.prompt,
    width: item.width,
    height: item.height,
    name: item.name
  }
}'''

new_code2 = '''// 选择子计划，右侧显示详情
function selectSubPlan(item) {
  // 把子计划数据转换成和任务一样的格式，方便右侧显示
  selected.value = {
    seq: item.index,
    job_id: 'subplan_' + item.index,
    state: 'pending',
    prompt: item.prompt,
    negativePrompt: item.negativePrompt,
    width: item.width,
    height: item.height,
    ratio: item.ratio,
    size: item.size,
    name: item.name,
    raw: item.raw
  }
}'''

content = content.replace(old_code2, new_code2)

# 修改右侧详情区域，显示更多字段
old_code3 = '''            <div class="tc-kv" v-if="selected.width && selected.height">
              <span class="tc-k">尺寸</span><span class="tc-v">{{ selected.width }} × {{ selected.height }}</span>
            </div>'''

new_code3 = '''            <div class="tc-kv" v-if="selected.width && selected.height">
              <span class="tc-k">尺寸</span><span class="tc-v">{{ selected.width }} × {{ selected.height }}</span>
            </div>
            <div class="tc-kv" v-if="selected.ratio">
              <span class="tc-k">比例</span><span class="tc-v">{{ selected.ratio }}</span>
            </div>
            <div class="tc-kv" v-if="selected.size">
              <span class="tc-k">预设尺寸</span><span class="tc-v">{{ selected.size }}</span>
            </div>
            <div class="tc-kv" v-if="selected.name">
              <span class="tc-k">图片名称</span><span class="tc-v">{{ selected.name }}</span>
            </div>'''

content = content.replace(old_code3, new_code3)

# 添加负面提示词显示
old_code4 = '''            <div class="tc-kv" v-if="selected.prompt">
              <span class="tc-k">提示词</span><span class="tc-v">{{ selected.prompt }}</span>
            </div>'''

new_code4 = '''            <div class="tc-kv" v-if="selected.prompt">
              <span class="tc-k">正面提示词</span><span class="tc-v">{{ selected.prompt }}</span>
            </div>
            <div class="tc-kv" v-if="selected.negativePrompt">
              <span class="tc-k">负面提示词</span><span class="tc-v">{{ selected.negativePrompt }}</span>
            </div>'''

content = content.replace(old_code4, new_code4)

# 保存文件
with open('src/components/QQTaskCenter.vue', 'w', encoding='utf-8') as f:
    f.write(content)

print('完整字段显示已添加')
