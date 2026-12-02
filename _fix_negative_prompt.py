# 读取文件
with open('src/components/QQTaskCenter.vue', 'r', encoding='utf-8') as f:
    content = f.read()

# 修复负面提示词字段名不匹配的问题
# 模板里用的是 negative_prompt，但是我们传的是 negativePrompt
old_code = '''              <span class="tc-k">负面提示词</span><span class="tc-v">{{ selected.negative_prompt }}</span>'''

new_code = '''              <span class="tc-k">负面提示词</span><span class="tc-v">{{ selected.negativePrompt || selected.negative_prompt }}</span>'''

content = content.replace(old_code, new_code)

# 保存文件
with open('src/components/QQTaskCenter.vue', 'w', encoding='utf-8') as f:
    f.write(content)

print('负面提示词字段名已修复')
