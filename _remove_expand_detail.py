# 读取文件
with open('src/components/QQTaskCenter.vue', 'r', encoding='utf-8') as f:
    content = f.read()

# 去掉左边计划项下面的子计划详情展开功能
old_code = '''                <!-- 展开的子计划详情 -->
                <div v-if="expandedPlans[p.plan_id]" class="tc-plan-detail">
                  <div class="tc-plan-detail-head">子计划详情（共 {{ expandedPlans[p.plan_id]?.length || 0 }} 条）</div>
                  <div class="tc-sub-plan-list">
                    <div v-for="(item, idx) in expandedPlans[p.plan_id] || []" :key="idx" class="tc-sub-plan">
                      <span class="tc-sub-name">{{ item.index }}. {{ item.prompt?.substring(0, 30) || item.name }}</span>
                      <span class="tc-sub-size">{{ item.width }}×{{ item.height }}</span>
                      <button class="qq-btn sm" @click="runSingleSubPlan(p.plan_id, idx)">下发</button>
                    </div>
                  </div>
                </div>'''

content = content.replace(old_code, '')

# 保存文件
with open('src/components/QQTaskCenter.vue', 'w', encoding='utf-8') as f:
    f.write(content)

print('左边展开详情功能已去掉')
