# 读取文件
with open('src/components/QQTaskCenter.vue', 'r', encoding='utf-8') as f:
    content = f.read()

# 修改计划项的点击事件，点击计划项时调用 selectPlan
old_code = '<div v-for="p in plans" :key="p.plan_id" class="tc-draft" :class="{ sched: p.schedule_enabled, ran: !!p.last_run_batch }">'

new_code = '<div v-for="p in plans" :key="p.plan_id" class="tc-draft" :class="{ sched: p.schedule_enabled, ran: !!p.last_run_batch, selected: selectedPlan?.plan_id === p.plan_id }" @click="selectPlan(p)">'

content = content.replace(old_code, new_code)

# 保存文件
with open('src/components/QQTaskCenter.vue', 'w', encoding='utf-8') as f:
    f.write(content)

print('计划项点击事件修改完成')
