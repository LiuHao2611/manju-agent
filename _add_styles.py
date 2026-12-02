# 读取文件
with open('src/components/QQTaskCenter.vue', 'r', encoding='utf-8') as f:
    content = f.read()

# 添加选中计划项的高亮样式
old_code = '.tc-draft-batch { color: #6fe3b0; cursor: pointer; text-decoration: underline dotted; margin-left: 3px; }'

new_code = '''.tc-draft-batch { color: #6fe3b0; cursor: pointer; text-decoration: underline dotted; margin-left: 3px; }
.tc-draft.selected { border-color: var(--primary, #6c5ce7); background: color-mix(in srgb, var(--primary, #6c5ce7) 8%, transparent); }
.tc-sub-plan { display: flex; align-items: center; gap: 8px; padding: 6px 8px; border-radius: 6px; }
.tc-sub-plan:hover { background: color-mix(in srgb, var(--txt) 5%, transparent); }
.tc-sub-index { width: 24px; height: 24px; display: flex; align-items: center; justify-content: center; background: color-mix(in srgb, var(--txt) 10%, transparent); border-radius: 4px; font-size: 12px; flex-shrink: 0; }
.tc-sub-prompt { flex: 1; font-size: 12px; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.tc-sub-size { font-size: 12px; color: var(--sub); flex-shrink: 0; }'''

content = content.replace(old_code, new_code)

# 保存文件
with open('src/components/QQTaskCenter.vue', 'w', encoding='utf-8') as f:
    f.write(content)

print('样式添加完成')
