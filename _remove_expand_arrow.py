# 读取文件
with open('src/components/QQTaskCenter.vue', 'r', encoding='utf-8') as f:
    content = f.read()

# 去掉展开箭头
old_code = '''                  <div class="tc-draft-head">
                    <span class="tc-expand-arrow" :class="{ open: expandedPlans[p.plan_id] }" @click.stop="togglePlanExpand(p.plan_id)">▶</span>
                    <span class="tc-draft-name">{{ p.name }}</span>
                  </div>'''

new_code = '''                  <div class="tc-draft-head">
                    <span class="tc-draft-name">{{ p.name }}</span>
                  </div>'''

content = content.replace(old_code, new_code)

# 保存文件
with open('src/components/QQTaskCenter.vue', 'w', encoding='utf-8') as f:
    f.write(content)

print('展开箭头已去掉')
