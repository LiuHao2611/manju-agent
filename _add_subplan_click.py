# 读取文件
with open('src/components/QQTaskCenter.vue', 'r', encoding='utf-8') as f:
    content = f.read()

# 给子计划项添加点击事件
old_code = '''                    <div v-for="(item, idx) in expandedPlans[p.plan_id] || []" :key="idx" class="tc-sub-plan">
                      <span class="tc-sub-name">{{ item.index }}. {{ item.prompt?.substring(0, 30) || item.name }}</span>
                      <span class="tc-sub-size">{{ item.width }}×{{ item.height }}</span>
                      <button class="qq-btn sm" @click="runSingleSubPlan(p.plan_id, idx)">下发</button>
                    </div>'''

new_code = '''                    <div v-for="(item, idx) in expandedPlans[p.plan_id] || []" :key="idx" class="tc-sub-plan" @click="selectSubPlan(item)">
                      <span class="tc-sub-index">{{ item.index }}</span>
                      <span class="tc-sub-name">{{ item.prompt?.substring(0, 30) || item.name }}</span>
                      <span class="tc-sub-size">{{ item.width }}×{{ item.height }}</span>
                      <button class="qq-btn sm" @click.stop="runSingleSubPlan(p.plan_id, idx)">下发</button>
                    </div>'''

content = content.replace(old_code, new_code)

# 添加 selectSubPlan 函数
old_code2 = '''// 单独下发子计划
function runSingleSubPlan(planId, idx) {
  toast.info('子计划下发功能开发中')
}'''

new_code2 = '''// 选择子计划，右侧显示详情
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
}

// 单独下发子计划
function runSingleSubPlan(planId, idx) {
  toast.info('子计划下发功能开发中')
}'''

content = content.replace(old_code2, new_code2)

# 修改右侧详情区域，让它能显示子计划的信息
old_code3 = '''            <div class="tc-kv" v-if="selected.params && Object.keys(selected.params).length">
              <span class="tc-k">参数</span><span class="tc-v">{{ fmtParams(selected.params) }}</span>
            </div>'''

new_code3 = '''            <div class="tc-kv" v-if="selected.params && Object.keys(selected.params).length">
              <span class="tc-k">参数</span><span class="tc-v">{{ fmtParams(selected.params) }}</span>
            </div>
            <div class="tc-kv" v-if="selected.width && selected.height">
              <span class="tc-k">尺寸</span><span class="tc-v">{{ selected.width }} × {{ selected.height }}</span>
            </div>'''

content = content.replace(old_code3, new_code3)

# 添加提示词显示
old_code4 = '''            <div class="tc-kv" v-if="selected.error">
              <span class="tc-k">错误</span><span class="tc-v bad">{{ selected.error }}</span>
            </div>'''

new_code4 = '''            <div class="tc-kv" v-if="selected.error">
              <span class="tc-k">错误</span><span class="tc-v bad">{{ selected.error }}</span>
            </div>
            <div class="tc-kv" v-if="selected.prompt">
              <span class="tc-k">提示词</span><span class="tc-v">{{ selected.prompt }}</span>
            </div>'''

content = content.replace(old_code4, new_code4)

# 保存文件
with open('src/components/QQTaskCenter.vue', 'w', encoding='utf-8') as f:
    f.write(content)

print('子计划点击事件已添加')
