# 读取文件
with open('src/components/QQTaskCenter.vue', 'r', encoding='utf-8') as f:
    content = f.read()

# 添加子计划项的样式
old_code = '.tc-sub-plan { display: flex; align-items: center; gap: 8px; padding: 6px 8px; border-radius: 6px; }'

new_code = '.tc-sub-plan { display: flex; align-items: center; gap: 8px; padding: 6px 8px; border-radius: 6px; cursor: pointer; }'

content = content.replace(old_code, new_code)

# 保存文件
with open('src/components/QQTaskCenter.vue', 'w', encoding='utf-8') as f:
    f.write(content)

print('子计划样式已添加')
