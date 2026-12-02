# 读取文件
with open('src/components/QQTaskCenter.vue', 'r', encoding='utf-8') as f:
    content = f.read()

# 1. 修改 select 函数，对数据做统一处理
old_select = '''function select(j) {
  selected.value = j
}'''

new_select = '''function select(j) {
  if (!j) {
    selected.value = null
    return
  }
  // 统一处理不同来源的数据，提取统一字段
  const unified = { ...j }
  
  // 从 params 里提取生图参数（如果有的话）
  if (j.params && typeof j.params === 'string') {
    try {
      const params = JSON.parse(j.params)
      unified.prompt = unified.prompt || params.prompt || params['正面提示词']
      unified.negativePrompt = unified.negativePrompt || params.negative_prompt || params['负面提示词']
      unified.width = unified.width || params.width || params['宽']
      unified.height = unified.height || params.height || params['高']
      unified.ratio = unified.ratio || params.ratio || params['比例']
      unified.size = unified.size || params.size || params['尺寸']
      unified.name = unified.name || params.name || params['图片名称']
    } catch (e) {
      // params 不是 JSON，忽略
    }
  }
  
  // 兼容不同字段名
  unified.negativePrompt = unified.negativePrompt || unified.negative_prompt
  unified.ratio = unified.ratio || unified.aspect_ratio
  unified.size = unified.size || unified.resolution
  
  selected.value = unified
}'''

content = content.replace(old_select, new_select)

# 2. 调整详情区域的字段顺序，统一框架
# 找到详情区域的开始部分
old_detail_start = '''            <div class="tc-kv" v-if="selected.seq">
              <span class="tc-k">序号</span><span class="tc-v">{{ selected.seq }}</span>
            </div>
            <div class="tc-kv" v-if="selected.job_id">
              <span class="tc-k">任务号</span><span class="tc-v">{{ selected.job_id }}</span>
            </div>
            <div class="tc-kv" v-if="selected.state">
              <span class="tc-k">状态</span><span class="tc-v">{{ stateText(selected.state) }}</span>
            </div>
            <div class="tc-kv" v-if="selected.platform">
              <span class="tc-k">平台号</span><span class="tc-v">{{ selected.platform }}</span>
            </div>
            <div class="tc-kv" v-if="selected.source">
              <span class="tc-k">来源</span><span class="tc-v">{{ sourceText(selected.source) }}</span>
            </div>
            <div class="tc-kv" v-if="selected.width && selected.height">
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
            </div>
            <div class="tc-kv" v-if="selected.busy_retries">
              <span class="tc-k">忙重试</span><span class="tc-v">{{ selected.busy_retries }} 次</span>
            </div>
            <div class="tc-kv" v-if="selected.error">
              <span class="tc-k">错误</span><span class="tc-v bad">{{ selected.error }}</span>
            </div>

            <div class="tc-kv" v-if="selected.enqueued_at">
              <span class="tc-k">入队时间</span><span class="tc-v">{{ fmtDT(selected.enqueued_at) }}</span>
            </div>
            <div class="tc-kv" v-if="selected.started_at">
              <span class="tc-k">开始执行</span><span class="tc-v">{{ fmtDT(selected.started_at) }}</span>
            </div>
            <div class="tc-kv" v-if="selected.finished_at">
              <span class="tc-k">完成时间</span><span class="tc-v">{{ fmtDT(selected.finished_at) }}</span>
            </div>
            <div class="tc-kv" v-if="selected.negativePrompt || selected.negative_prompt">
              <span class="tc-k">负面提示词</span><span class="tc-v">{{ selected.negativePrompt || selected.negative_prompt }}</span>
            </div>
            <div class="tc-kv" v-if="selected.plan_index">
              <span class="tc-k">计划序号</span><span class="tc-v">{{ selected.plan_index }}</span>
            </div>'''

new_detail_start = '''            <!-- 基本信息 -->
            <div class="tc-kv" v-if="selected.seq || selected.plan_index">
              <span class="tc-k">序号</span><span class="tc-v">{{ selected.seq || selected.plan_index }}</span>
            </div>
            <div class="tc-kv" v-if="selected.job_id">
              <span class="tc-k">任务号</span><span class="tc-v">{{ selected.job_id }}</span>
            </div>
            <div class="tc-kv" v-if="selected.state">
              <span class="tc-k">状态</span><span class="tc-v">{{ stateText(selected.state) }}</span>
            </div>
            <div class="tc-kv" v-if="selected.platform">
              <span class="tc-k">平台号</span><span class="tc-v">{{ selected.platform }}</span>
            </div>
            <div class="tc-kv" v-if="selected.source">
              <span class="tc-k">来源</span><span class="tc-v">{{ sourceText(selected.source) }}</span>
            </div>

            <!-- 生图参数 -->
            <div class="tc-kv" v-if="selected.name">
              <span class="tc-k">图片名称</span><span class="tc-v">{{ selected.name }}</span>
            </div>
            <div class="tc-kv" v-if="selected.width && selected.height">
              <span class="tc-k">尺寸</span><span class="tc-v">{{ selected.width }} × {{ selected.height }}</span>
            </div>
            <div class="tc-kv" v-if="selected.ratio">
              <span class="tc-k">比例</span><span class="tc-v">{{ selected.ratio }}</span>
            </div>
            <div class="tc-kv" v-if="selected.size">
              <span class="tc-k">预设尺寸</span><span class="tc-v">{{ selected.size }}</span>
            </div>

            <!-- 时间信息 -->
            <div class="tc-kv" v-if="selected.enqueued_at">
              <span class="tc-k">入队时间</span><span class="tc-v">{{ fmtDT(selected.enqueued_at) }}</span>
            </div>
            <div class="tc-kv" v-if="selected.started_at">
              <span class="tc-k">开始执行</span><span class="tc-v">{{ fmtDT(selected.started_at) }}</span>
            </div>
            <div class="tc-kv" v-if="selected.finished_at">
              <span class="tc-k">完成时间</span><span class="tc-v">{{ fmtDT(selected.finished_at) }}</span>
            </div>

            <!-- 其他信息 -->
            <div class="tc-kv" v-if="selected.busy_retries">
              <span class="tc-k">忙重试</span><span class="tc-v">{{ selected.busy_retries }} 次</span>
            </div>
            <div class="tc-kv" v-if="selected.error">
              <span class="tc-k">错误</span><span class="tc-v bad">{{ selected.error }}</span>
            </div>'''

content = content.replace(old_detail_start, new_detail_start)

# 3. 把底部的提示词部分改成正面提示词和负面提示词都放一起
old_prompt_section = '''          <div class="tc-prompt-box">
            <div class="tc-k">提示词</div>
            <div class="tc-prompt">{{ selected.prompt }}</div>
          </div>'''

new_prompt_section = '''          <!-- 正面提示词 -->
          <div class="tc-prompt-box" v-if="selected.prompt">
            <div class="tc-k">正面提示词</div>
            <div class="tc-prompt">{{ selected.prompt }}</div>
          </div>

          <!-- 负面提示词 -->
          <div class="tc-prompt-box" v-if="selected.negativePrompt || selected.negative_prompt">
            <div class="tc-k">负面提示词</div>
            <div class="tc-prompt">{{ selected.negativePrompt || selected.negative_prompt }}</div>
          </div>'''

content = content.replace(old_prompt_section, new_prompt_section)

# 保存文件
with open('src/components/QQTaskCenter.vue', 'w', encoding='utf-8') as f:
    f.write(content)

print('详情区域已统一调整')
