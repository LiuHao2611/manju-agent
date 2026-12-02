# 读取文件
with open('src/components/QQTaskCenter.vue', 'r', encoding='utf-8') as f:
    content = f.read()

# 恢复展开箭头
old_code = '''                  <div class="tc-draft-head">
                    <span class="tc-draft-name">{{ p.name }}</span>
                  </div>'''

new_code = '''                  <div class="tc-draft-head">
                    <span class="tc-expand-arrow" :class="{ open: expandedPlans[p.plan_id] }" @click.stop="togglePlanExpand(p.plan_id)">▶</span>
                    <span class="tc-draft-name">{{ p.name }}</span>
                  </div>'''

content = content.replace(old_code, new_code)

# 恢复左边的子计划详情展开功能
old_code2 = '''                </div>
                <div class="tc-draft-ops">'''

new_code2 = '''                </div>
                <!-- 展开的子计划详情 -->
                <div v-if="expandedPlans[p.plan_id]" class="tc-plan-detail">
                  <div class="tc-plan-detail-head">子计划详情（共 {{ expandedPlans[p.plan_id]?.length || 0 }} 条）</div>
                  <div class="tc-sub-plan-list">
                    <div v-for="(item, idx) in expandedPlans[p.plan_id] || []" :key="idx" class="tc-sub-plan">
                      <span class="tc-sub-name">{{ item.index }}. {{ item.prompt?.substring(0, 30) || item.name }}</span>
                      <span class="tc-sub-size">{{ item.width }}×{{ item.height }}</span>
                      <button class="qq-btn sm" @click="runSingleSubPlan(p.plan_id, idx)">下发</button>
                    </div>
                  </div>
                </div>
                <div class="tc-draft-ops">'''

content = content.replace(old_code2, new_code2)

# 保存文件
with open('src/components/QQTaskCenter.vue', 'w', encoding='utf-8') as f:
    f.write(content)

print('左边展开功能已恢复')
