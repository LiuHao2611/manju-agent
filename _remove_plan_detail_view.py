# 读取文件
with open('src/components/QQTaskCenter.vue', 'r', encoding='utf-8') as f:
    content = f.read()

# 去掉我之前加的右边的计划详情视图
old_code = '''        <div v-if="!selected && !selectedPlan" class="tc-empty">
          <div class="tc-empty-ico">🖱️</div>
          <div>点左边任意一条看详情</div>
        </div>

        <!-- 计划详情视图 -->
        <div v-if="selectedPlan && !selected" class="tc-detail-body">
          <div class="tc-detail-card">
            <div class="tc-kv">
              <span class="tc-k">计划名称</span><span class="tc-v">{{ selectedPlan.name }}</span>
            </div>
            <div class="tc-kv">
              <span class="tc-k">通道</span><span class="tc-v">{{ selectedPlan.channel === 'online' ? '在线' : '本地' }}</span>
            </div>
            <div class="tc-kv">
              <span class="tc-k">导入时间</span><span class="tc-v">{{ fmtTs(selectedPlan.created_at) }}</span>
            </div>
            <div class="tc-kv" v-if="selectedPlan.last_run_at">
              <span class="tc-k">执行时间</span><span class="tc-v">{{ fmtTs(selectedPlan.last_run_at) }}</span>
            </div>
            <div class="tc-kv">
              <span class="tc-k">模板</span><span class="tc-v">{{ planTemplateName(selectedPlan) }}</span>
            </div>
          </div>

          <div class="tc-detail-card">
            <div class="tc-detail-head">子计划列表（{{ planDetails[selectedPlan.plan_id]?.length || 0 }} 条）</div>
            <div class="tc-sub-plan-list">
              <div v-for="(item, idx) in planDetails[selectedPlan.plan_id] || []" :key="idx" class="tc-sub-plan">
                <span class="tc-sub-index">{{ idx + 1 }}</span>
                <span class="tc-sub-prompt" :title="item.prompt">{{ item.prompt?.substring(0, 40) || item.name }}</span>
                <span class="tc-sub-size">{{ item.width }}×{{ item.height }}</span>
                <button class="qq-btn sm" @click.stop="runSingleSubPlan(selectedPlan.plan_id, idx)">下发</button>
              </div>
            </div>
          </div>
        </div>

        <div v-if="selected" class="tc-detail-body">'''

new_code = '''        <div v-if="!selected" class="tc-empty">
          <div class="tc-empty-ico">🖱️</div>
          <div>点左边任意一条看详情</div>
        </div>

        <div v-else class="tc-detail-body">'''

content = content.replace(old_code, new_code)

# 保存文件
with open('src/components/QQTaskCenter.vue', 'w', encoding='utf-8') as f:
    f.write(content)

print('右边计划详情视图已去掉')
